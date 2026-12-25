import { describe, expect, it } from "vitest";
import { buildCitationItems, buildCitationItemsFromContext } from "./citation";

describe("buildCitationItems", () => {
  it("parses [n] citations and replaces existing t query param", () => {
    const items = buildCitationItems("Content [0] and [1]", {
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
    const items = buildCitationItems("Content [0]", {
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
    const items = buildCitationItems("Only [2]", {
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
    const items = buildCitationItems("Content [0]", {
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
  expect(buildCitationItems("Read more [0]", {
    video_url: [""],
    title: ["CNN Lecture"],
    filename: ["cnn.txt"],
    start_timestamp: ["00:01:05"],
    end_timestamp: ["00:02:00"],
    confidence: ["high"],
  })).toEqual([{
    index: 0,
    marker: "[0]",
    title: "CNN Lecture",
    filename: "cnn.txt",
    start_timestamp: "00:01:05",
    end_timestamp: "00:02:00",
    confidence: "high",
    video_url: "",
    warning: "missing_url",
  }]);

  expect(buildCitationItemsFromContext("Read more [0]", [{
    title: "CNN Lecture",
    filename: "cnn.txt",
    start_timestamp: "00:01:05",
    end_timestamp: "00:02:00",
    video_url: "",
  }])[0]).toMatchObject({
    title: "CNN Lecture",
    start_timestamp: "00:01:05",
    video_url: "",
    warning: "missing_url",
  });
});

it("keeps legacy shorthand citation URLs usable", () => {
  const text = "Read [0] and [1].";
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

it("reads no citations from code or math", () => {
  const text = "\uFEFFSee [0]. `a[1]` $x[1]$\n\n$$\ny[1]\n$$\n\n```python\nz[1]\n```";
  const metadata = {
    video_url: ["https://youtu.be/a", "https://youtu.be/b"],
    title: ["", ""], filename: ["", ""], start_timestamp: ["", ""],
    end_timestamp: ["", ""], confidence: ["high", "high"],
  };

  expect(buildCitationItems(text, metadata).map(({ index }) => index)).toEqual([0]);
  expect(buildCitationItemsFromContext(text, [{}, {}]).map(({ index }) => index)).toEqual([0]);
});
