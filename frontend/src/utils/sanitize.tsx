import React from "react";

const INLINE_TOKEN_RE = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;

function isSafeHttpUrl(url: string): boolean {
  try {
    const parsed = new URL(url, "https://example.invalid");
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function renderInline(text: string, keyPrefix: string): React.ReactNode[] {
  const parts = text.split(INLINE_TOKEN_RE);
  return parts.map((part, idx) => {
    const key = `${keyPrefix}-${idx}`;
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={key}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={key} className="chat-inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("[") && part.includes("](") && part.endsWith(")")) {
      const splitIdx = part.indexOf("](");
      const label = part.slice(1, splitIdx);
      const href = part.slice(splitIdx + 2, -1).trim();
      if (isSafeHttpUrl(href) && (href.startsWith("http://") || href.startsWith("https://"))) {
        return (
          <a
            key={key}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="chat-safe-link"
          >
            {label}
          </a>
        );
      }
      return <span key={key}>{label}</span>;
    }
    return <React.Fragment key={key}>{part}</React.Fragment>;
  });
}

/**
 * Safely renders AI-generated Markdown (including fenced code blocks) without dangerouslySetInnerHTML.
 * Raw HTML tags are rendered as inert escaped text by React.
 */
export function SafeMarkdownText({ content }: { content: string }): React.ReactElement {
  const lines = content.split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];
  let inCodeBlock = false;
  let codeLang = "";
  let codeLines: string[] = [];

  const flushList = (keyIdx: number) => {
    if (listItems.length === 0) return;
    blocks.push(
      <ul key={`ul-${keyIdx}`} className="chat-md-list">
        {listItems.map((item, idx) => (
          <li key={`li-${keyIdx}-${idx}`}>{renderInline(item, `li-${keyIdx}-${idx}`)}</li>
        ))}
      </ul>
    );
    listItems = [];
  };

  lines.forEach((rawLine, idx) => {
    const trimmed = rawLine.trim();

    if (trimmed.startsWith("```")) {
      if (!inCodeBlock) {
        flushList(idx);
        inCodeBlock = true;
        codeLang = trimmed.slice(3).trim();
        codeLines = [];
      } else {
        blocks.push(
          <pre key={`pre-${idx}`} className="chat-code-block">
            {codeLang && <div className="chat-code-lang">{codeLang}</div>}
            <code>{codeLines.join("\n")}</code>
          </pre>
        );
        inCodeBlock = false;
        codeLang = "";
        codeLines = [];
      }
      return;
    }

    if (inCodeBlock) {
      codeLines.push(rawLine);
      return;
    }

    if (/^[-*•]\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^[-*•]\s+/, ""));
      return;
    }
    if (/^\d+\.\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^\d+\.\s+/, ""));
      return;
    }
    flushList(idx);
    if (!trimmed) {
      return;
    }
    blocks.push(
      <p key={`p-${idx}`} className="chat-md-paragraph">
        {renderInline(trimmed, `p-${idx}`)}
      </p>
    );
  });

  if (inCodeBlock && codeLines.length > 0) {
    blocks.push(
      <pre key="pre-end" className="chat-code-block">
        {codeLang && <div className="chat-code-lang">{codeLang}</div>}
        <code>{codeLines.join("\n")}</code>
      </pre>
    );
  }
  flushList(lines.length);

  return <div className="chat-md-root">{blocks}</div>;
}
