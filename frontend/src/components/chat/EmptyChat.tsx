import { motion } from 'framer-motion';
import { PromptBar, type AttachmentInput, type PendingFile } from './PromptBar';
import { QuickPrompt } from './QuickPrompt';
import claimtrailIcon from '../../assets/claimtrail-icon.svg';

export default function EmptyChat({
  promptActive,
  setPromptActive,
  promptText,
  setPromptText,
  promptFocusToken = 0,
  promptSelectionMode = 'cursor-end',
  handleImageUpload,
  uploadedImages,
  removeImage,
  onSubmit,
  onViewAllImages,
  setGalleryIsFromMessage,
  onManageQuickPromptsClick,
  uploadsInProgress = false,
  hasQueuedSubmit = false,
  quickPrompts = [],
  onQuickPromptClick,
}: {
  promptActive: boolean;
  setPromptActive: (active: boolean) => void;
  promptText: string;
  setPromptText: (text: string) => void;
  promptFocusToken?: number;
  promptSelectionMode?: 'cursor-end' | 'select-all';
  handleImageUpload: (files: AttachmentInput) => void;
  uploadedImages: PendingFile[];
  removeImage: (id: string) => void;
  onSubmit: () => void;
  onViewAllImages: () => void;
  setGalleryIsFromMessage: (val: boolean) => void;
  onManageQuickPromptsClick?: () => void;
  uploadsInProgress?: boolean;
  hasQueuedSubmit?: boolean;
  quickPrompts?: { text: string; value?: string; icon?: React.ReactNode }[];
  onQuickPromptClick?: (text: string) => void;
}) {
  return (
    <motion.div
      className="box-border content-stretch flex flex-col items-center justify-center py-0 w-full"
      style={{ gap: 'var(--spacing-8xl)' }}
      data-id="empty-chat"
      initial={false}
      transition={{ duration: 0.3, ease: 'easeInOut' }}
    >
      <div className="flex flex-col items-center gap-[18px] w-full max-w-[620px]">
        <span
          aria-hidden="true"
          className="inline-block size-[56px] bg-[var(--alias-text---icons-primary)]"
          style={{
            maskImage: `url("${claimtrailIcon}")`,
            WebkitMaskImage: `url("${claimtrailIcon}")`,
            maskSize: 'contain',
            WebkitMaskSize: 'contain',
            maskRepeat: 'no-repeat',
            WebkitMaskRepeat: 'no-repeat',
            maskPosition: 'center',
            WebkitMaskPosition: 'center',
          }}
        />
        <div className="flex flex-col items-center gap-[6px] w-full">
          <p
            className="text-center w-full font-['Inter',sans-serif] font-semibold text-[28px] leading-[34px] tracking-[-0.02em] text-[var(--alias-text---icons-primary)]"
          >
            From patent claims to product evidence.
          </p>
          <p
            className="text-center w-full max-w-[420px] font-['Inter',sans-serif] text-[15px] leading-[22px] text-[var(--alias-text---icons-tertiary)]"
          >
            Enter a patent publication number to discover candidate products and inspect their claim mappings.
          </p>
        </div>
      </div>

      <div className="w-full max-w-[620px]">
        <PromptBar
          isActive={promptActive}
          onClick={() => setPromptActive(true)}
          promptText={promptText}
          setPromptText={setPromptText}
          focusToken={promptFocusToken}
          focusSelectionMode={promptSelectionMode}
          handleImageUpload={handleImageUpload}
          uploadedImages={uploadedImages}
          removeImage={removeImage}
          onSubmit={onSubmit}
          onViewAllImages={onViewAllImages}
          setGalleryIsFromMessage={setGalleryIsFromMessage}
          uploadsInProgress={uploadsInProgress}
          hasQueuedSubmit={hasQueuedSubmit}
        />
      </div>

      {(quickPrompts.length > 0 || onManageQuickPromptsClick) && (
        <div className="flex flex-col items-center gap-3 w-full max-w-[620px]">
          {quickPrompts.length > 0 && (
            <div className="flex flex-wrap gap-2 w-full justify-center">
              {quickPrompts.map((prompt) => (
                <QuickPrompt
                  key={`${prompt.text}:${prompt.value ?? prompt.text}`}
                  text={prompt.text}
                  value={prompt.value}
                  icon={prompt.icon}
                  onClick={onQuickPromptClick}
                />
              ))}
            </div>
          )}
          {onManageQuickPromptsClick && (
            <button
              type="button"
              onClick={onManageQuickPromptsClick}
              className="text-[12px] font-medium text-[var(--alias-text---icons-tertiary)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
            >
              More options
            </button>
          )}
        </div>
      )}

    </motion.div>
  );
}
