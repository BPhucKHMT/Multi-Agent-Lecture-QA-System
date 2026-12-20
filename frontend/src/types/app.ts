export type AppSection = "chatspace" | "summaryhub";

export type DiscussionContext = {
  title: string;
  summaryText?: string; // Summary text injected into Chatspace
};
