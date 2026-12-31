import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { Download, FileAudio, FileSpreadsheet, FileText, FileType, Play, Presentation, X } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { extractUrls, isVideoFile, isAudioFile, extractJsonObject, getFilenameFromUrl } from '../../utils/extra';
import { resolveApiAssetUrl } from '../../api/client';
import { downloadAsset } from '../../utils/download';
import { ImagePreview } from './ImagePreview';

const ThreeDModelViewer = lazy(() =>
  import('./ThreeDModelViewer').then((module) => ({ default: module.ThreeDModelViewer })),
);

function stripWrappingCodeFence(text: string): string {
  const match = text.match(/^```(?:markdown)?\s*\n([\s\S]*?)\n\s*```\s*$/);
  return match ? match[1] : text;
}

function InlineImage(props: {
  src: string;
  alt?: string;
  imgClass?: string;
  isDownloadable?: boolean;
  dataIdPrefix?: string;
  images?: string[];
  startIndex?: number;
}) {
  const { src, alt, imgClass, isDownloadable, dataIdPrefix, images, startIndex } = props;
  const resolvedSrc = resolveApiAssetUrl(src);
  const resolvedImages = (images || [src]).map(resolveApiAssetUrl);
  const [isVisible, setIsVisible] = useState(true);
  const [isModalOpen, setIsModalOpen] = useState(false);

  const handleError = useCallback(() => setIsVisible(false), []);
  const closeModal = useCallback(() => setIsModalOpen(false), []);

  useEffect(() => {
    if (!isModalOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setIsModalOpen(false);
    };
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [isModalOpen]);

  if (!isVisible) return null;

  return (
    <>
      <div className="group inline-block">
        <div className="relative">
          {isDownloadable && (
            <button
              className="absolute right-3 top-3 cursor-pointer opacity-0 transition-opacity duration-200 group-hover:opacity-100 z-10 bg-black/50 rounded-full p-1.5"
              data-id={dataIdPrefix ? `${dataIdPrefix}-download` : 'inline-image-download'}
              onClick={async (event) => {
                event.stopPropagation();
                event.preventDefault();
                try {
                  await downloadAsset(resolvedSrc, 'image');
                } catch (e) {
                  console.error('Download failed', e);
                }
              }}
            >
              <Download className="size-4 text-white" />
            </button>
          )}
          <img
            src={resolvedSrc}
            alt={alt || ''}
            data-id={dataIdPrefix ? `${dataIdPrefix}-image` : 'inline-image'}
            onError={handleError}
            onClick={() => setIsModalOpen(true)}
            className={imgClass || 'rounded-lg border border-[var(--alias-border-subtle)] transition-all duration-200 cursor-pointer max-w-full max-h-48 min-h-32 object-cover'}
          />
        </div>
      </div>
      {isModalOpen && (
        <ImagePreview
          images={resolvedImages}
          startIndex={startIndex ?? 0}
          closeModal={closeModal}
        />
      )}
    </>
  );
}

function InlineVideo({
  src,
  role,
  description,
}: {
  src: string;
  role: string;
  description?: string;
}) {
  const resolvedSrc = resolveApiAssetUrl(src);
  const modalVideoRef = useRef<HTMLVideoElement | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);

  const closeModal = useCallback(() => setIsModalOpen(false), []);

  useEffect(() => {
    if (!isModalOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setIsModalOpen(false);
    };
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [isModalOpen]);

  useEffect(() => {
    if (!isModalOpen) return;
    const videoEl = modalVideoRef.current;
    if (!videoEl) return;
    videoEl.currentTime = 0;
    videoEl.play().catch(() => {});
  }, [isModalOpen, resolvedSrc]);

  return (
    <>
      <button
        type="button"
        onClick={() => setIsModalOpen(true)}
        className="group relative flex h-full w-full items-center justify-center overflow-hidden rounded-lg bg-black"
        aria-label={description ? `Play video: ${description}` : 'Play video'}
      >
        <video
          key={resolvedSrc}
          muted
          playsInline
          preload="metadata"
          className={`h-full w-full object-cover opacity-90 transition-transform duration-200 group-hover:scale-[1.02] ${
            role === 'user' ? 'max-h-full' : ''
          }`}
        >
          <source src={resolvedSrc} />
        </video>
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/80 via-black/25 to-black/10" />
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-2 px-2 text-white">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-black/65 ring-1 ring-white/20">
            <Play className="ml-0.5 h-4 w-4 fill-current" />
          </div>
          <span className="line-clamp-2 text-center text-[11px] font-medium leading-tight">
            {role === 'assistant' ? 'Play recording' : 'Play video'}
          </span>
        </div>
      </button>
      {isModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4"
          onClick={closeModal}
          role="dialog"
          aria-modal="true"
          aria-label={description || 'Video player'}
        >
          <div
            className="relative w-full max-w-4xl rounded-2xl border border-white/10 bg-[#0B0B0B] p-3 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <button
              type="button"
              onClick={closeModal}
              className="absolute right-3 top-3 z-10 inline-flex h-9 w-9 items-center justify-center rounded-full bg-black/60 text-white transition-colors hover:bg-black/80"
              aria-label="Close video"
            >
              <X className="h-4 w-4" />
            </button>
            <video
              ref={modalVideoRef}
              src={resolvedSrc}
              controls
              autoPlay
              playsInline
              preload="metadata"
              className="max-h-[78vh] w-full rounded-xl bg-black"
            />
            {description && (
              <p className="px-1 pt-3 text-sm text-white/80">
                {description}
              </p>
            )}
          </div>
        </div>
      )}
    </>
  );
}

function UserMessage({
  content,
  mediaItems,
  onViewAllImages,
}: {
  content: string;
  mediaItems: MediaItem[];
  onViewAllImages?: () => void;
}) {
  const visibleMedia = mediaItems.slice(0, 3);
  const remainingCount = mediaItems.length - 3;
  const previewImage = visibleMedia.find((media) => media.isImage);

  return (
    <div className="flex flex-col gap-3 items-end w-full">
      <div className="flex gap-3 items-end w-full justify-end">
        <div className="flex flex-col gap-3 items-end max-w-[85%] sm:max-w-[80%] lg:max-w-[75%]">
          {mediaItems.length > 0 && (
            <div className="flex gap-3 flex-wrap justify-end" style={{ minWidth: 'max-content', maxWidth: '88%' }}>
              {visibleMedia.map((media, idx) => (
                <div key={idx} className="relative rounded-md shrink-0 w-16 h-16">
                  <div className="absolute inset-0 rounded-md overflow-hidden">
                    <div className="flex justify-center py-2">
                      {media.isImage ? (
                        <InlineImage src={media.url} alt="Image" imgClass="w-full h-full object-cover cursor-pointer" isDownloadable />
                      ) : media.isFile ? (
                        <FileAttachmentThumbnail media={media} compact />
                      ) : (
                        <InlineVideo src={media.url} role={media.role} description={media.description} />
                      )}
                    </div>
                  </div>
                  <div className="absolute border border-[var(--alias-border-subtle)] inset-0 rounded-md pointer-events-none" />
                </div>
              ))}
              {remainingCount > 0 && (
                <div
                  className="relative w-16 h-16 shrink-0 cursor-pointer hover:opacity-80 transition-opacity"
                  onClick={() => onViewAllImages?.()}
                >
                  <div className="absolute inset-0 rounded-md overflow-hidden">
                    {previewImage ? (
                      <img alt="" className="absolute inset-0 w-full h-full object-cover" src={previewImage.url} style={{ filter: 'brightness(0.4)' }} />
                    ) : (
                      <div className="absolute inset-0 bg-[var(--alias-surface-subtle)]" />
                    )}
                  </div>
                  <div className="absolute border border-[var(--alias-border-subtle)] inset-0 rounded-md pointer-events-none" />
                  <p className="absolute inset-0 flex items-center justify-center font-medium text-white text-xs z-10">
                    +{remainingCount}
                  </p>
                </div>
              )}
            </div>
          )}
          <div className="bg-[var(--alias-surface-subtle)] border border-[var(--alias-border-subtle)] rounded-[14px] rounded-br-[4px] px-[14px] py-[10px] w-full">
            <p className="text-[var(--alias-text---icons-primary)] text-sm leading-relaxed break-words font-['Inter',sans-serif]" style={{ overflowWrap: 'anywhere' }}>
              {content}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

interface MediaItem {
  key: string;
  url: string;
  isImage: boolean;
  isVideo: boolean;
  isAudio: boolean;
  isFile: boolean;
  imageIndex: number;
  role: string;
  description?: string;
}

function getFileExtension(url: string): string {
  const fileName = getFilenameFromUrl(url).split('?')[0].toLowerCase();
  const dotIndex = fileName.lastIndexOf('.');
  return dotIndex >= 0 ? fileName.slice(dotIndex) : '';
}

function isImageAttachment(url: string): boolean {
  return ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg', '.heic'].includes(
    getFileExtension(url),
  );
}

function getAttachmentKind(url: string): 'image' | 'video' | 'audio' | 'file' {
  if (isVideoFile(url)) return 'video';
  if (isAudioFile(url)) return 'audio';
  if (isImageAttachment(url)) return 'image';
  return 'file';
}

function FileAttachmentThumbnail({
  media,
  compact = false,
}: {
  media: MediaItem;
  compact?: boolean;
}) {
  const fileName = getFilenameFromUrl(media.url);
  const extension = getFileExtension(media.url);
  if (extension === '.stl') {
    return (
      <Suspense fallback={<div className="flex h-full min-h-20 items-center justify-center bg-[#09101f] text-[10px] text-white/60">Loading 3D viewer…</div>}>
        <ThreeDModelViewer url={media.url} compact={compact} />
      </Suspense>
    );
  }
  const isSpreadsheet = ['.csv', '.xlsx', '.xls'].includes(extension);
  const isPresentation = ['.ppt', '.pptx'].includes(extension);
  const isAudio = ['.mp3', '.wav', '.ogg'].includes(extension);
  const isPdf = extension === '.pdf';
  const Icon = isSpreadsheet ? FileSpreadsheet : isPresentation ? Presentation : isAudio ? FileAudio : isPdf ? FileType : FileText;
  const handleDownload = async () => {
    try {
      await downloadAsset(media.url, fileName || 'file');
    } catch (error) {
      console.error('Download failed', error);
    }
  };

  return (
    <div
      className={`group relative flex h-full w-full cursor-pointer flex-col items-center justify-center rounded-lg border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-subtle)] text-center ${
        compact ? 'px-1 py-1' : 'px-2 py-3'
      }`}
      title={fileName}
      onClick={() => void handleDownload()}
    >
      <button
        type="button"
        className={`absolute z-10 inline-flex cursor-pointer items-center justify-center rounded-full bg-black/50 text-white transition-opacity duration-200 ${
          compact
            ? 'right-1 top-1 h-5 w-5 opacity-100'
            : 'right-2 top-2 h-7 w-7 opacity-0 group-hover:opacity-100'
        }`}
        data-id={compact ? 'file-attachment-download-compact' : 'file-attachment-download'}
        onClick={async (event) => {
          event.stopPropagation();
          await handleDownload();
        }}
        aria-label={`Download ${fileName}`}
      >
        <Download className={compact ? 'h-3 w-3' : 'h-4 w-4'} />
      </button>
      <Icon className={compact ? 'mb-1 h-5 w-5 text-[var(--alias-text---icons-tertiary)]' : 'mb-1.5 h-7 w-7 text-[var(--alias-text---icons-tertiary)]'} />
      <span
        className={`line-clamp-2 break-all font-['Inter',sans-serif] text-[var(--alias-text---icons-tertiary)] ${
          compact ? 'text-[8px] leading-tight' : 'text-[10px] leading-tight'
        }`}
      >
        {compact ? extension.replace('.', '').toUpperCase() || 'FILE' : fileName}
      </span>
    </div>
  );
}

function MediaGrid({
  mediaItems,
  onViewAll,
}: {
  mediaItems: MediaItem[];
  onViewAll: () => void;
}) {
  const modelItems = mediaItems.filter((media) => getFileExtension(media.url) === '.stl');
  const otherMedia = mediaItems.filter((media) => getFileExtension(media.url) !== '.stl');
  const visibleMedia = otherMedia.slice(0, 3);
  const remainingCount = otherMedia.length - 3;
  const allImageUrls = mediaItems.filter(m => m.isImage).map(m => m.url);

  return (
    <div className="w-full space-y-4">
      {modelItems.length > 0 && (
        <div className="space-y-3" data-id="rfq-3d-viewer-stack">
          {modelItems.map((media) => (
            <div key={media.key} className="h-72 w-full overflow-hidden rounded-xl sm:h-96">
              <FileAttachmentThumbnail media={media} />
            </div>
          ))}
        </div>
      )}
      {otherMedia.length > 0 && <div className="grid grid-cols-4 gap-3">
        {visibleMedia.map((media, idx) => (
          <div key={idx} className="flex flex-col gap-1">
            <div className="aspect-square rounded-lg overflow-hidden border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] relative">
              {media.isImage ? (
                <InlineImage
                  src={media.url}
                  alt={media.description || 'Image'}
                  imgClass="w-full h-full object-cover cursor-pointer"
                  isDownloadable
                  images={allImageUrls}
                  startIndex={idx}
                />
              ) : media.isFile ? (
                <FileAttachmentThumbnail media={media} />
              ) : (
                <InlineVideo src={media.url} role={media.role} description={media.description} />
              )}
              <div className="absolute border border-[var(--alias-border-subtle)] inset-[-0.5px] rounded-[8.5px] pointer-events-none" aria-hidden="true" />
            </div>
            {media.description && (
              <p className="text-xs text-[var(--alias-text---icons-tertiary)] px-0.5 line-clamp-2">{media.description}</p>
            )}
          </div>
        ))}
        {remainingCount > 0 && (
          <button
            onClick={onViewAll}
            className="aspect-square rounded-lg border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] flex flex-col items-center justify-center hover:bg-[var(--alias-surface-subtle)] transition-colors cursor-pointer"
          >
            <p className="font-medium text-[var(--alias-text---icons-primary)] text-[12px] text-center px-2 leading-tight">
              Click here to view<br />{remainingCount} more
            </p>
          </button>
        )}
      </div>}
    </div>
  );
}

export function MessageBlocks({
  msg,
  setGalleryImages,
  setShowImageGallery,
  setGalleryIsFromMessage,
}: {
  msg: Record<string, unknown>;
  isActive?: boolean;
  setGalleryImages: (imgs: MediaItem[]) => void;
  setShowImageGallery: (show: boolean) => void;
  setGalleryIsFromMessage: (val: boolean) => void;
}) {
  const role = msg.role as string;
  const content = (msg.content as string) || '';
  const attachmentMarker = 'Attached file(s):';
  const attachmentIndex = content.indexOf(attachmentMarker);
  const displayContent = attachmentIndex === -1 ? content : content.slice(0, attachmentIndex).trimEnd();

  const urls = extractUrls(content);
  const mediaItems: MediaItem[] = [];

  const pushMediaItem = (url: string, index: number, forcedType?: 'image' | 'video' | 'audio', description?: string) => {
    const derivedType = forcedType
      ? forcedType
      : getAttachmentKind(url);
    mediaItems.push({
      key: `${url}-${index}`,
      url,
      isImage: derivedType === 'image',
      isVideo: derivedType === 'video',
      isAudio: derivedType === 'audio',
      isFile: derivedType === 'file',
      imageIndex: index + 1,
      role: role,
      description,
    });
  };

  if (urls.length > 0) {
    urls.forEach((url, index) => {
      const isExplicitUserAttachment = attachmentIndex >= 0;
      const isAssistantArtifact = role !== 'user' && url.includes('/file-stores/download/');
      if (isExplicitUserAttachment || isAssistantArtifact) {
        pushMediaItem(url, index);
      }
    });
  }

  const uiComponent = (msg.additional_kwargs as Record<string, unknown>)?.ui_components as Record<string, unknown> | undefined;
  if (uiComponent?.name === 'image_output_display_ui_component') {
    const uiProps = uiComponent.props as Record<string, unknown> | undefined;
    const imageUrls = uiProps?.image_urls as string[] | undefined;
    const imageDescs = uiProps?.image_descriptions as string[] | undefined;
    imageUrls?.forEach((url, index) => pushMediaItem(url, index, 'image', imageDescs?.[index]));
  } else if (uiComponent?.name === 'video_output_display_ui_component') {
    const uiProps = uiComponent.props as Record<string, unknown> | undefined;
    const videoUrls = uiProps?.video_urls as string[] | undefined;
    const videoDescs = uiProps?.video_descriptions as string[] | undefined;
    videoUrls?.forEach((url, index) => pushMediaItem(url, index, 'video', videoDescs?.[index]));
  }

  if (msg.type === 'thinking') {
    return (
      <div className="flex items-center gap-2 text-[var(--alias-text---icons-tertiary)] text-sm">
        <span>Thinking</span>
        <div className="flex items-center gap-1">
          <div className="size-2 rounded-full bg-[var(--alias-text---icons-tertiary)] animate-pulse" />
          <div className="size-2 rounded-full bg-[var(--alias-text---icons-tertiary)] animate-pulse [animation-delay:120ms]" />
          <div className="size-2 rounded-full bg-[var(--alias-text---icons-tertiary)] animate-pulse [animation-delay:240ms]" />
        </div>
      </div>
    );
  }

  const jsonData = extractJsonObject(content);
  if (Object.keys(jsonData).length) {
    const { model, scene, additionalPrompt, prompt, subject } = jsonData as Record<string, unknown>;
    const summaryItems: string[] = [];
    if (subject) summaryItems.push(`Type: ${subject}`);
    if ((model as Record<string, unknown>)?.name) summaryItems.push(`Model: ${(model as Record<string, unknown>).name}`);
    if ((scene as Record<string, unknown>)?.name) summaryItems.push(`Scene: ${(scene as Record<string, unknown>).name}`);
    if (additionalPrompt || prompt) summaryItems.push(`Prompt: ${additionalPrompt || prompt}`);
    if (summaryItems.length) {
      return (
        <div className="overflow-auto themed-scrollbar mt-2 pb-4 text-[13px] leading-relaxed text-[var(--alias-text---icons-tertiary)]" style={{ opacity: 0.7 }}>
          {summaryItems.map((item, i) => <div key={i}>{item}</div>)}
        </div>
      );
    }
  }

  if (role === 'user') {
    return (
      <div className="whitespace-pre-wrap text-[15px] leading-relaxed">
        <UserMessage
          content={displayContent}
          mediaItems={mediaItems}
          onViewAllImages={() => {
            setGalleryImages(mediaItems);
            setGalleryIsFromMessage(true);
            setShowImageGallery(true);
          }}
        />
      </div>
    );
  }

  return (
    <>
      <div
        className={`markdown-body text-[15px] leading-relaxed font-['Inter',sans-serif] min-h-[32px] ${
          mediaItems.length > 0 ? 'mb-4' : 'mb-0'
        }`}
      >
        <ReactMarkdown remarkPlugins={[remarkGfm]}>
          {stripWrappingCodeFence(displayContent)}
        </ReactMarkdown>
      </div>
      <MediaGrid
        mediaItems={mediaItems}
        onViewAll={() => {
          setGalleryImages(mediaItems);
          setGalleryIsFromMessage(true);
          setShowImageGallery(true);
        }}
      />
    </>
  );
}
