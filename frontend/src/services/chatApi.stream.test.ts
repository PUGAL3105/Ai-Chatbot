import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, chatApi } from "./chatApi";

function makeSseStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

describe("chatApi.sendMessageStream", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("parses split meta, delta, and done SSE frames", async () => {
    const stream = makeSseStream([
      'event: meta\ndata: {"conversation_id":"c1","sources":[{"document_id":"d1","document_title":"User Guide","page":4,"chunk_id":"ch1","score":0.9}]}\n\n',
      'event: delta\ndata: {"delta":"Hello "}\n\nevent: del',
      'ta\ndata: {"delta":"world!"}\n\n',
      'event: done\ndata: {"message_id":"m1","suggested_navigation":{"route_key":"reports","label":"Open Reports"},"pending_action":null}\n\n',
    ]);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(stream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        })
      )
    );

    const onMeta = vi.fn();
    const onDelta = vi.fn();
    const onDone = vi.fn();
    const onError = vi.fn();

    await chatApi.sendMessageStream("jwt", "Hi", null, {
      onMeta,
      onDelta,
      onDone,
      onError,
    });

    expect(onMeta).toHaveBeenCalledWith(
      expect.objectContaining({ conversation_id: "c1" })
    );
    expect(onDelta).toHaveBeenNthCalledWith(1, "Hello ");
    expect(onDelta).toHaveBeenNthCalledWith(2, "world!");
    expect(onDone).toHaveBeenCalledWith(
      expect.objectContaining({ message_id: "m1" })
    );
    expect(onError).not.toHaveBeenCalled();
  });

  it("handles malformed SSE JSON safely via onError", async () => {
    const stream = makeSseStream(["event: delta\ndata: {not-valid-json\n\n"]);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(stream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        })
      )
    );

    const onError = vi.fn();
    await chatApi.sendMessageStream("jwt", "Hi", null, { onError });

    expect(onError).toHaveBeenCalledWith(
      expect.objectContaining({ error_code: "malformed_sse_event" })
    );
  });

  it("throws ApiError on non-200 HTTP response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Unauthorized", error_code: "auth_failed" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        })
      )
    );

    await expect(
      chatApi.sendMessageStream("bad-jwt", "Hi", null, {})
    ).rejects.toBeInstanceOf(ApiError);
  });
});
