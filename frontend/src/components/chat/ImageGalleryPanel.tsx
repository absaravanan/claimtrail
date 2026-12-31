import { motion } from 'framer-motion';
import { X, Download } from 'lucide-react';
import { getFilenameFromUrl } from '../../utils/extra';
import { downloadAsset } from '../../utils/download';

interface ImageGalleryPanelProps {
  images: Array<{ id?: string; url: string; name?: string }>;
  onClose: () => void;
  onRemoveImage?: (id: string) => void;
  showRemoveButton?: boolean;
  inline?: boolean;
}

export function ImageGalleryPanel({
  images,
  onClose,
  onRemoveImage,
  showRemoveButton = true,
  inline = false,
}: ImageGalleryPanelProps) {
  return (
    <motion.div
      className={
        inline
          ? 'fixed inset-0 z-50 flex h-full w-full flex-col bg-[var(--alias-surface-base)] sm:static sm:z-auto sm:w-[480px] sm:shrink-0 sm:border-l sm:border-[var(--alias-border-subtle)]'
          : 'fixed right-0 top-0 bottom-0 z-50 flex w-[480px] flex-col border-l border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] shadow-2xl'
      }
      initial={inline ? { opacity: 1, x: 0 } : { x: '100%' }}
      animate={inline ? { opacity: 1, x: 0 } : { x: 0 }}
      exit={inline ? { opacity: 1, x: 0 } : { x: '100%' }}
      transition={{ type: 'spring', damping: 25, stiffness: 200 }}
    >
      <div className="flex items-center justify-between border-b border-[var(--alias-border-subtle)] p-4">
        <h2 className="font-medium text-[var(--alias-text---icons-primary)]">Images</h2>
        <button onClick={onClose} className="rounded-lg p-1.5 hover:bg-[var(--alias-surface-subtle)] transition-colors">
          <X className="w-5 h-5 text-[var(--alias-text---icons-secondary)]" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-4 themed-scrollbar">
        <div className={inline ? 'grid grid-cols-3 gap-2' : 'grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3'}>
          {images.map((image, idx) => (
            <motion.div
              key={idx}
              className="group relative aspect-square overflow-hidden rounded-lg border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]"
              initial={{ opacity: 0, scale: 0.9 }}
              animate={{ opacity: 1, scale: 1 }}
              transition={{ duration: 0.2 }}
            >
              <div className="relative group inline-block w-full h-full">
                <button
                  className="absolute right-3 top-3 cursor-pointer opacity-0 transition-opacity duration-200 group-hover:opacity-100 z-10 bg-black/50 rounded-full p-1.5"
                  onClick={async (event) => {
                    event.stopPropagation();
                    try {
                      await downloadAsset(image.url, image.name || 'image');
                    } catch (e) {
                      console.error('Download failed', e);
                    }
                  }}
                >
                  <Download className="size-4 text-white" />
                </button>
                <img src={image.url} alt={image.name || ''} className="w-full h-full object-cover" />
              </div>
              {showRemoveButton && onRemoveImage && image.id && (
                <button
                  onClick={() => {
                    onRemoveImage(image.id!);
                    if (images.length === 1) onClose();
                  }}
                  className="absolute top-2 right-2 rounded-full bg-[var(--alias-fill-error-solid)] p-1.5 opacity-0 transition-opacity group-hover:opacity-100"
                >
                  <X className="w-3.5 h-3.5 text-white" />
                </button>
              )}
              <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-black/70 to-transparent p-2">
                <p className="text-white text-[10px] truncate">{image.name || getFilenameFromUrl(image.url)}</p>
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </motion.div>
  );
}
