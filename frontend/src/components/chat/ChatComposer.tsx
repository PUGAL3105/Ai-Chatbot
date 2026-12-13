import React from "react";

interface ChatComposerProps {
  inputValue: string;
  onChangeInput: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  onAttachClick: () => void;
  onFileSelected: (file: File | null) => void;
  isLoading: boolean;
  isUploadingDoc: boolean;
  enterToSend: boolean;
  inputRef: React.RefObject<HTMLTextAreaElement>;
  fileInputRef: React.RefObject<HTMLInputElement>;
}

export const ChatComposer: React.FC<ChatComposerProps> = ({
  inputValue,
  onChangeInput,
  onSend,
  onStop,
  onAttachClick,
  onFileSelected,
  isLoading,
  isUploadingDoc,
  enterToSend,
  inputRef,
  fileInputRef,
}) => {
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (enterToSend && e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSend();
    }
  };

  return (
    <div className="rr-composer-shell">
      <div className="rr-composer-row">
        <div className="rr-composer">
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx"
            className="rr-hidden-file"
            aria-label="Attach PDF or DOCX document"
            onChange={(e) => {
              onFileSelected(e.target.files?.[0] ?? null);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            className="rr-attach-btn"
            onClick={onAttachClick}
            disabled={isLoading || isUploadingDoc}
            title="Attach PDF or DOCX (Admin)"
            aria-label="Attach document"
          >
            {isUploadingDoc ? "⏳" : "📎"}
          </button>

          <textarea
            ref={inputRef}
            className="rr-composer-input"
            rows={1}
            value={inputValue}
            onChange={(e) => onChangeInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Type your message here..."
            aria-label="Message input"
            disabled={isLoading}
          />
        </div>

        {isLoading ? (
          <button
            type="button"
            className="rr-stop-circle-btn"
            onClick={onStop}
            aria-label="Stop generating"
            title="Stop generating"
          >
            ■
          </button>
        ) : (
          <button
            type="button"
            className="rr-send-circle-btn"
            onClick={onSend}
            disabled={!inputValue.trim()}
            aria-label="Send message"
            title="Send message"
          >
            ➤
          </button>
        )}
      </div>
    </div>
  );
};
