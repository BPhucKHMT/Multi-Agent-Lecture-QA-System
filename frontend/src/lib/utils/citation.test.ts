import { describe, expect, it } from "vitest";
import { buildCitationItems, buildCitationItemsFromContext, findCitationMarkers } from "./citation";

describe("buildCitationItems", () => {
  it("parses [n] citations and replaces existing t query param", () => {
    const items = buildCitationItems("Noi dung [0] va [1]", {
      video_url: ["https://youtube.com/watch?v=a", "https://youtu.be/b?t=2"],
      title: ["Video A", "Video B"],
      filename: ["a.txt", "b.txt"],
      start_timestamp: ["00:01:05", "00:00:10"],
      end_timestamp: ["00:01:20", "00:00:20"],
      confidence: ["high", "low"],
    });

    expect(items).toEqual([
      {
        index: 0,
        marker: "[0]",
        title: "Video A",
        filename: "a.txt",
        start_timestamp: "00:01:05",
        end_timestamp: "00:01:20",
        confidence: "high",
        video_url: "https://youtube.com/watch?v=a&t=65",
      },
      {
        index: 1,
        marker: "[1]",
        title: "Video B",
        filename: "b.txt",
        start_timestamp: "00:00:10",
        end_timestamp: "00:00:20",
        confidence: "low",
        video_url: "https://youtu.be/b?t=10",
      },
    ]);
  });

  it("appends t query param for URL without existing query", () => {
    const items = buildCitationItems("Noi dung [0]", {
      video_url: ["https://youtu.be/b"],
      title: ["Video B"],
      filename: ["b.txt"],
      start_timestamp: ["00:00:10"],
      end_timestamp: ["00:00:20"],
      confidence: ["low"],
    });

    expect(items).toEqual([
      {
        index: 0,
        marker: "[0]",
        title: "Video B",
        filename: "b.txt",
        start_timestamp: "00:00:10",
        end_timestamp: "00:00:20",
        confidence: "low",
        video_url: "https://youtu.be/b?t=10",
      },
    ]);
  });

  it("returns out_of_range warning when citation has no video", () => {
    const items = buildCitationItems("Chi co [2]", {
      video_url: ["https://youtube.com/watch?v=a"],
      title: ["Video A"],
      filename: ["a.txt"],
      start_timestamp: ["00:00:05"],
      end_timestamp: ["00:00:10"],
      confidence: ["medium"],
    });

    expect(items).toEqual([
      {
        index: 2,
        marker: "[2]",
        title: "",
        filename: "",
        start_timestamp: "",
        end_timestamp: "",
        confidence: "",
        video_url: "",
        warning: "out_of_range",
      },
    ]);
  });

  it("rejects citation URL with unsafe protocol", () => {
    const items = buildCitationItems("Noi dung [0]", {
      video_url: ["javascript:alert(1)"],
      title: ["Unsafe"],
      filename: ["unsafe.txt"],
      start_timestamp: ["00:00:03"],
      end_timestamp: ["00:00:05"],
      confidence: ["low"],
    });

    expect(items).toEqual([
      {
        index: 0,
        marker: "[0]",
        title: "Unsafe",
        filename: "unsafe.txt",
        start_timestamp: "00:00:03",
        end_timestamp: "00:00:05",
        confidence: "low",
        video_url: "",
        warning: "unsafe_url",
      },
    ]);
  });
});

it("retains the indexed source when a video URL is unavailable", () => {
  expect(buildCitationItems("Đọc thêm [0]", {
    video_url: [""],
    title: ["Bài giảng CNN"],
    filename: ["cnn.txt"],
    start_timestamp: ["00:01:05"],
    end_timestamp: ["00:02:00"],
    confidence: ["high"],
  })).toEqual([{
    index: 0,
    marker: "[0]",
    title: "Bài giảng CNN",
    filename: "cnn.txt",
    start_timestamp: "00:01:05",
    end_timestamp: "00:02:00",
    confidence: "high",
    video_url: "",
    warning: "missing_url",
  }]);

  expect(buildCitationItemsFromContext("Đọc thêm [0]", [{
    title: "Bài giảng CNN",
    filename: "cnn.txt",
    start_timestamp: "00:01:05",
    end_timestamp: "00:02:00",
    video_url: "",
  }])[0]).toMatchObject({
    title: "Bài giảng CNN",
    start_timestamp: "00:01:05",
    video_url: "",
    warning: "missing_url",
  });
});

it("renders only prose citations and keeps legacy shorthand URLs usable", () => {
  const text = "Đọc [0] rồi dùng ``a[100] + `alias``.\n\n> ```js\n> a[101]\n> ````\n\n    a[102]\n\n\\[103] [1]";
  const first = { video_url: "example.test/lecture" };
  const second = { video_url: "//example.test/other" };
  const metadata = {
    video_url: [first.video_url, second.video_url],
    title: ["", ""], filename: ["", ""], start_timestamp: ["", ""],
    end_timestamp: ["", ""], confidence: ["high", "high"],
  };
  const indexes = (items: { index: number }[]) => items.map(({ index }) => index);
  expect(indexes(buildCitationItemsFromContext(text, [first, second]))).toEqual([0, 1]);
  expect(indexes(buildCitationItems(text, metadata))).toEqual([0, 1]);
  expect(buildCitationItems(text, metadata).map(({ video_url }) => video_url)).toEqual([
    "https://example.test/lecture", "https://example.test/other",
  ]);
});

it("uses Markdown container boundaries and preserves the original prose marker position", () => {
  const text = "- ```js\n  a[42]\n  ```\n\n> - ~~~js\n>   a[43]\n>   ~~~\n\n- Bước 1:\n\n    Đọc [2].";
  expect(findCitationMarkers(text)).toEqual([{ index: 2, marker: "[2]", offset: text.indexOf("[2]") }]);
});

it.each([
  "Dùng $a[42]$ rồi xem bài giảng [0].",
  "> - $$\n>   a[42]\n>   $$$\n\nGiá $5, đọc [0].",
  "$$$a[42]$$$ rồi đọc [0].",
  "Giá $5, đọc [0].",
  "So sánh $5 và $$10, đọc [0].",
  "Xem https://example.test/items[42]/details rồi đọc [0].",
  "Xem www.example.test/items[42]/details rồi đọc [0].",
  "Xem [https://example.test/lecture] rồi đọc [0].",
  "Xem [https://example.test/items[42]/details] rồi đọc \\[42], &#91;42], và [0].",
  "Đọc [0] rồi xem [https://example.test/items[42]/details].",
])("returns only prose markers with their original offsets (%s)", (text) => {
  expect(findCitationMarkers(text)).toEqual([{ index: 0, marker: "[0]", offset: text.indexOf("[0]") }]);
  expect(buildCitationItemsFromContext(text, [{ video_url: "https://example.test/video" }])
    .map(({ index }) => index)).toEqual([0]);
});
