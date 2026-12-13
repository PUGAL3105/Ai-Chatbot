import React, { useId, useState } from "react";
import type { SourceReference } from "../../types/chat";

interface SourceCitationsProps {
  sources: SourceReference[];
}

export const SourceCitations: React.FC<SourceCitationsProps> = ({ sources }) => {
  const [expanded, setExpanded] = useState(false);
  const listId = useId();

  if (!sources || sources.length === 0) {
    return null;
  }

  const primary = sources[0];
  const primaryLabel = primary.section
    ? `${primary.document_title} > ${primary.section} (p. ${primary.page})`
    : `${primary.document_title} (p. ${primary.page})`;

  return (
    <div className="chat-sources">
      <button
        type="button"
        className="chat-source-toggle"
        onClick={() => setExpanded((prev) => !prev)}
        aria-expanded={expanded}
        aria-controls={listId}
      >
        <span className="chat-source-icon" aria-hidden="true">
          📄
        </span>
        <span className="chat-source-label">
          Source: {primaryLabel}
          {sources.length > 1 ? ` (+${sources.length - 1} more)` : ""}
        </span>
        <span className="chat-source-caret" aria-hidden="true">
          {expanded ? "▴" : "▾"}
        </span>
      </button>

      {expanded && (
        <ul
          id={listId}
          className="chat-source-list"
          aria-label="Source references"
        >
          {sources.map((src) => (
            <li key={`${src.chunk_id}-${src.page}`} className="chat-source-item">
              <span className="chat-source-doc">{src.document_title}</span>
              {src.section && (
                <span className="chat-source-sep"> &gt; {src.section}</span>
              )}
              <span className="chat-source-page"> — Page {src.page}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
