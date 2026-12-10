import { createContext, createElement, useCallback, useContext, useMemo, useRef, useState, useEffect, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { useNavigate } from "react-router-dom";
import { AUTH_EXPIRED_EVENT } from "../lib/api/client";
import { streamChat, fetchChatHistory, fetchChatSessions, deleteChatSession, normalizeRagResponse } from "../lib/api/chat";
import type { ChatRequest } from "../types/api";
import type { RagResponse } from "../types/rag";

type ConversationMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  isStreaming?: boolean;
  response?: RagResponse;
  tempContext?: any[];
};

type ChatSession = {
  session_id: string;
  title: string;
  created_at: string;
};

type ConversationStoreValue = {
  conversationId: string;
  messages: ConversationMessage[];
  sessions: ChatSession[];
  isLoading: boolean;
  chatTurn: "pending" | "complete" | null;
  historyLoadFailed: boolean;
  error: string | null;
  canRetryLastFailedPrompt: boolean;
  sendPrompt: (prompt: string) => Promise<void>;
  retryLastFailedPrompt: () => Promise<void>;
  retryConversationLoad: () => Promise<void>;
  clearConversation: () => void;
  clearError: () => void;
  addMessage: (message: Omit<ConversationMessage, "id">) => void;
  streamingStatus: string | null;
  switchSession: (sessionId: string) => Promise<void>;
  deletingSessionId: string | null;
  deleteConversation: (sessionId: string) => Promise<boolean>;
  refreshSessions: () => Promise<ChatSession[] | undefined>;
  login: (accessToken: string, refreshToken: string) => Promise<void>;
  logout: () => void;
};

type FailedPromptState = {
  prompt: string;
  payload: ChatRequest;
};

const ConversationStoreContext = createContext<ConversationStoreValue | null>(null);
const INTERRUPTED_SESSION_REFRESH_MS = 750;

export function hasVisibleStreamToken(token: string): boolean {
  return /\S/.test(token);
}

function splitTypewriterText(text: string, maxChars = 12): string[] {
  const chunks: string[] = [];
  let current = "";

  for (const char of text) {
    current += char;
    if (current.length >= maxChars && /[\s.,;:!?)]/.test(char)) {
      chunks.push(current);
      current = "";
    }
  }

  if (current) chunks.push(current);
  return chunks;
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function toFinalAssistantMessage(message: ConversationMessage, metadata: RagResponse): ConversationMessage {
  return {
    ...message,
    isStreaming: false,
    response: metadata,
    content: metadata.text && metadata.text.length > 0 ? metadata.text : message.content,
  };
}

function withAssistantContent(
  messages: ConversationMessage[],
  assistantMessageId: string,
  updater: (message: ConversationMessage) => ConversationMessage,
): ConversationMessage[] {
  const index = messages.findIndex((message) => message.id === assistantMessageId);
  if (index < 0) return messages;
  const updated = [...messages];
  updated[index] = updater(messages[index]);
  return updated;
}

async function playTypewriterFallback(
  text: string,
  appendContent: (chunk: string) => void,
): Promise<void> {
  for (const chunk of splitTypewriterText(text)) {
    appendContent(chunk);
    await wait(/[.!?]\s*$/.test(chunk) ? 90 : 34);
  }
}

function createMessageId(role: "user" | "assistant"): string {
  return `${role}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function createConversationId(): string {
  const cryptoApi = globalThis.crypto;
  if (cryptoApi && typeof cryptoApi.randomUUID === "function") {
    return cryptoApi.randomUUID();
  }
  return `conversation-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function ConversationStoreProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const [conversationId, setConversationId] = useState(() => createConversationId());
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [deletingSessionId, setDeletingSessionId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [chatTurn, setChatTurn] = useState<ConversationStoreValue["chatTurn"]>(null);
  const [failedConversationLoad, setFailedConversationLoad] = useState<{ sessionId?: string } | null>(null);
  const historyLoadFailed = failedConversationLoad !== null;
  const [streamingStatus, setStreamingStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failedPromptState, setFailedPromptState] = useState<FailedPromptState | null>(null);
  const inFlightLockRef = useRef(false);
  const requestTokenRef = useRef(0);
  const sessionRequestRef = useRef(0);
  const sessionFollowUpRef = useRef<number | undefined>(undefined);
  const deletionRef = useRef<{ sessionId: string; controller: AbortController } | null>(null);

  const streamControllerRef = useRef<AbortController | null>(null);

  const invalidateRequest = useCallback(() => {
    requestTokenRef.current += 1;
    streamControllerRef.current?.abort();
    streamControllerRef.current = null;
    inFlightLockRef.current = false;
  }, []);

  const resetConversation = useCallback((sessionId = createConversationId()) => {
    const interruptedStream = streamControllerRef.current !== null;
    invalidateRequest();
    setMessages([]);
    setIsLoading(false);
    setChatTurn(null);
    setFailedConversationLoad(null);
    setStreamingStatus(null);
    setError(null);
    setFailedPromptState(null);
    setConversationId(sessionId);
    return interruptedStream;
  }, [invalidateRequest]);

  const refreshSessions = useCallback(async () => {
    const requestToken = ++sessionRequestRef.current;
    try {
      const data = await fetchChatSessions();
      if (requestToken !== sessionRequestRef.current) return;
      setSessions(data);
      return data;
    } catch (err) {
      if (requestToken === sessionRequestRef.current) throw err;
    }
  }, []);

  const refreshSidebar = useCallback(() => {
    void refreshSessions().catch((err) => console.error("Failed to fetch sessions:", err));
  }, [refreshSessions]);

  const resetSessionRefresh = useCallback(() => {
    sessionRequestRef.current += 1;
    window.clearTimeout(sessionFollowUpRef.current);
    sessionFollowUpRef.current = undefined;
    deletionRef.current?.controller.abort();
    deletionRef.current = null;
    setDeletingSessionId(null);
  }, []);

  const reconcileInterruptedStream = useCallback(() => {
    refreshSidebar();
    window.clearTimeout(sessionFollowUpRef.current);
    sessionFollowUpRef.current = window.setTimeout(() => {
      sessionFollowUpRef.current = undefined;
      refreshSidebar();
    }, INTERRUPTED_SESSION_REFRESH_MS);
  }, [refreshSidebar]);

  const clearConversation = useCallback(() => {
    if (resetConversation()) reconcileInterruptedStream();
  }, [reconcileInterruptedStream, resetConversation]);

  const loadConversation = useCallback(async (sessionId?: string) => {
    if (sessionId !== undefined && deletionRef.current?.sessionId === sessionId) return;
    const interruptedStream = resetConversation(sessionId);
    const requestToken = requestTokenRef.current;
    inFlightLockRef.current = true;
    setIsLoading(true);
    setStreamingStatus("Đang tải cuộc hội thoại...");
    if (sessionId !== undefined && interruptedStream) reconcileInterruptedStream();
    try {
      if (sessionId === undefined) {
        setSessions([]);
        const data = await refreshSessions();
        if (requestToken !== requestTokenRef.current) return;
        if (!data) throw new Error("Không thể tải danh sách hội thoại.");
        sessionId = data[0]?.session_id;
        if (sessionId !== undefined) setConversationId(sessionId);
      }
      if (sessionId === undefined) return;

      const history = await fetchChatHistory(sessionId);
      if (requestToken !== requestTokenRef.current) return;
      setMessages(history.map((h) => ({
        id: h.id,
        role: h.role,
        content: h.content,
        response: h.metadata_json ? normalizeRagResponse(h.metadata_json) : undefined,
      })));
    } catch {
      if (requestToken === requestTokenRef.current) {
        setFailedConversationLoad({ sessionId });
        setError(sessionId === undefined ? "Không thể tải danh sách hội thoại." : "Không thể tải cuộc hội thoại này.");
      }
    } finally {
      if (requestToken === requestTokenRef.current) {
        inFlightLockRef.current = false;
        setIsLoading(false);
        setStreamingStatus(null);
      }
    }
  }, [refreshSessions, reconcileInterruptedStream, resetConversation]);

  const retryConversationLoad = useCallback(async () => {
    if (failedConversationLoad && !inFlightLockRef.current) {
      await loadConversation(failedConversationLoad.sessionId);
    }
  }, [failedConversationLoad, loadConversation]);

  const switchSession = useCallback(async (sessionId: string) => {
    if (sessionId !== conversationId || historyLoadFailed) await loadConversation(sessionId);
  }, [conversationId, historyLoadFailed, loadConversation]);

  const deleteConversation = useCallback(async (sessionId: string) => {
    const wasOpen = sessionId === conversationId;
    if (deletionRef.current || (wasOpen && inFlightLockRef.current)) return false;

    const deletion = { sessionId, controller: new AbortController() };
    const requestToken = requestTokenRef.current;
    deletionRef.current = deletion;
    setDeletingSessionId(sessionId);
    try {
      await deleteChatSession(sessionId, deletion.controller.signal);
      if (deletionRef.current !== deletion) return false;

      const stillOpen = wasOpen && requestToken === requestTokenRef.current;
      if (stillOpen) resetConversation();
      setSessions((previous) => previous.filter((session) => session.session_id !== sessionId));
      refreshSidebar();
      return stillOpen;
    } catch (error) {
      if (deletionRef.current === deletion) throw error;
      return false;
    } finally {
      if (deletionRef.current === deletion) {
        deletionRef.current = null;
        setDeletingSessionId(null);
      }
    }
  }, [conversationId, refreshSidebar, resetConversation]);

  useEffect(() => {
    if (localStorage.getItem("access_token")) void loadConversation();
    return () => {
      resetSessionRefresh();
      invalidateRequest();
    };
  }, [invalidateRequest, loadConversation, resetSessionRefresh]);

  const sendPrompt = useCallback(
    async (prompt: string, retryPayload?: ChatRequest) => {
      const userPrompt = prompt.trim();
      if (!userPrompt || inFlightLockRef.current || historyLoadFailed
        || deletionRef.current?.sessionId === conversationId) {
        return;
      }

      inFlightLockRef.current = true;
      const requestToken = ++requestTokenRef.current;
      const controller = new AbortController();
      streamControllerRef.current = controller;

      const optimisticUserMessage: ConversationMessage = {
        id: createMessageId("user"),
        role: "user",
        content: userPrompt,
      };

      const nextMessages = [...messages, optimisticUserMessage];
      const payload: ChatRequest = retryPayload ?? {
        conversation_id: conversationId,
        user_message: userPrompt,
        turn_id: createConversationId(),
      };

      const assistantMessageId = createMessageId("assistant");
      const optimisticAssistantMessage: ConversationMessage = {
        id: assistantMessageId,
        role: "assistant",
        content: "",
        isStreaming: true,
      };

      flushSync(() => {
        setMessages([...nextMessages, optimisticAssistantMessage]);
        setError(null);
        setFailedPromptState(null);
        setIsLoading(true);
        setChatTurn("pending");
        setStreamingStatus("Đang gửi yêu cầu...");
      });

      let interrupted = true;
      try {
        let isFirstToken = true;
        let hasReceivedVisibleToken = false;

        await streamChat(
          payload,
          (token) => {
            if (requestToken !== requestTokenRef.current) return;
            if (isFirstToken && hasVisibleStreamToken(token)) {
              setIsLoading(false);
              isFirstToken = false;
              hasReceivedVisibleToken = true;
              setStreamingStatus(null);
            }
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === assistantMessageId 
                  ? { ...msg, content: msg.content + token } 
                  : msg
              )
            );
          },
          (metadata, serverConvId) => {
            if (requestToken !== requestTokenRef.current) return;
            if (serverConvId) setConversationId(serverConvId);
            setIsLoading(false);
            setStreamingStatus(null);
            const hasBase64 = metadata.text?.includes("data:image/png;base64,");
            const shouldPlayFallback = Boolean(metadata.text) && !hasReceivedVisibleToken && !hasBase64;
            if (shouldPlayFallback) {
              const chunks = splitTypewriterText(metadata.text);
              const [firstChunk = "", ...remainingChunks] = chunks;
              setMessages((prev) =>
                withAssistantContent(prev, assistantMessageId, (msg) => ({
                  ...msg,
                  isStreaming: false,
                  response: undefined,
                  content: firstChunk,
                })),
              );

              void playTypewriterFallback(remainingChunks.join(""), (chunk) => {
                if (requestToken !== requestTokenRef.current) return;
                setMessages((prev) =>
                  withAssistantContent(prev, assistantMessageId, (msg) => ({
                    ...msg,
                    content: msg.content + chunk,
                  })),
                );
              }).then(() => {
                if (requestToken !== requestTokenRef.current) return;
                setMessages((prev) =>
                  withAssistantContent(prev, assistantMessageId, (msg) => toFinalAssistantMessage(msg, metadata)),
                );
                setChatTurn("complete");
              });
            } else {
              setMessages((prev) =>
                withAssistantContent(prev, assistantMessageId, (msg) => toFinalAssistantMessage(msg, metadata)),
              );
              setChatTurn("complete");
            }
          },
          (docs) => {
            if (requestToken !== requestTokenRef.current) return;
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === assistantMessageId 
                  ? { ...msg, tempContext: docs } 
                  : msg
              )
            );
          },
          (status) => {
            if (requestToken !== requestTokenRef.current) return;
            setStreamingStatus(status);
          },
          (error) => {
            throw error;
          },
          controller.signal,
        );
        interrupted = false;
      } catch (requestError) {
        if (requestToken !== requestTokenRef.current) return;
        setMessages((prev) => prev.filter(m => m.id !== optimisticUserMessage.id && m.id !== assistantMessageId));
        setChatTurn(null);
        setFailedPromptState({ prompt: userPrompt, payload });
        setError(requestError instanceof Error ? requestError.message : "Không thể gửi câu hỏi.");
      } finally {
        if (requestToken === requestTokenRef.current) {
          streamControllerRef.current = null;
          inFlightLockRef.current = false;
          setIsLoading(false);
          setStreamingStatus(null);
          if (interrupted) reconcileInterruptedStream();
          else refreshSidebar();
        }
      }
    },
    [conversationId, historyLoadFailed, messages, reconcileInterruptedStream, refreshSidebar],
  );

  const retryLastFailedPrompt = useCallback(async () => {
    if (!failedPromptState || inFlightLockRef.current) return;
    await sendPrompt(failedPromptState.prompt, failedPromptState.payload);
  }, [failedPromptState, sendPrompt]);

  const login = useCallback(async (accessToken: string, refreshToken: string) => {
    resetSessionRefresh();
    localStorage.setItem("access_token", accessToken);
    localStorage.setItem("refresh_token", refreshToken);

    await loadConversation();
  }, [loadConversation, resetSessionRefresh]);

  const logout = useCallback(() => {
    resetSessionRefresh();
    localStorage.removeItem("access_token");
    localStorage.removeItem("refresh_token");
    resetConversation();
    setSessions([]);
  }, [resetConversation, resetSessionRefresh]);

  useEffect(() => {
    const handleAuthExpired = () => {
      logout();
      navigate("/login", { replace: true });
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, handleAuthExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, handleAuthExpired);
  }, [logout, navigate]);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  const addMessage = useCallback((message: Omit<ConversationMessage, "id">) => {
    setMessages((prev) => [
      ...prev,
      {
        ...message,
        id: createMessageId(message.role),
      },
    ]);
  }, []);

  const value = useMemo(
    () => ({
      conversationId,
      messages,
      sessions,
      isLoading,
      chatTurn,
      historyLoadFailed,
      error,
      canRetryLastFailedPrompt: Boolean(failedPromptState),
      sendPrompt: (prompt: string) => sendPrompt(prompt),
      retryLastFailedPrompt,
      retryConversationLoad,
      clearConversation,
      clearError,
      addMessage,
      streamingStatus,
      switchSession,
      deletingSessionId,
      deleteConversation,
      refreshSessions,
      login,
      logout,
    }),
    [clearConversation, clearError, conversationId, deletingSessionId, deleteConversation, error, failedPromptState, historyLoadFailed, isLoading, chatTurn, messages, retryConversationLoad, retryLastFailedPrompt, sendPrompt, addMessage, streamingStatus, sessions, switchSession, refreshSessions, login, logout],
  );

  return createElement(ConversationStoreContext.Provider, { value }, children);
}

export function useConversationStore(): ConversationStoreValue {
  const context = useContext(ConversationStoreContext);
  if (!context) {
    throw new Error("useConversationStore must be used within ConversationStoreProvider");
  }

  return context;
}

export type { ConversationMessage };
