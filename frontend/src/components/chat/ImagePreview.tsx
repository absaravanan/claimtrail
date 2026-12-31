import { useState } from 'react';
import { ChevronLeft, ChevronRight, X } from 'lucide-react';

interface ImagePreviewProps {
  images: string[];
  startIndex?: number;
  closeModal: () => void;
}

export function ImagePreview({ images, startIndex = 0, closeModal }: ImagePreviewProps) {
  const [index, setIndex] = useState(startIndex);
  const count = images.length;
  const current = index >= 0 && index < count ? index : 0;
  const button = 'rounded-full bg-black/60 p-2 text-white hover:bg-black/80';

  return (
    <div
      role="dialog"
      aria-label="Image preview"
      className="fixed inset-0 z-50 flex items-center justify-center gap-3 bg-black/80 backdrop-blur-sm"
    >
      <button type="button" onClick={closeModal} className={`absolute right-4 top-4 ${button}`} aria-label="Close">
        <X className="size-5" />
      </button>
      {count > 1 && (
        <button type="button" className={button} aria-label="Previous image" onClick={() => setIndex((current + count - 1) % count)}>
          <ChevronLeft className="size-5" />
        </button>
      )}
      {count > 0 && (
        <img src={images[current]} alt={`Image ${current + 1} of ${count}`} className="max-h-[80vh] min-w-0 max-w-[80vw] rounded-lg object-contain shadow-2xl" />
      )}
      {count > 1 && (
        <>
          <button type="button" className={button} aria-label="Next image" onClick={() => setIndex((current + 1) % count)}>
            <ChevronRight className="size-5" />
          </button>
          <div className="absolute bottom-4 flex max-w-full gap-1.5 overflow-x-auto">
            {images.map((_, i) => (
              <button
                key={i}
                type="button"
                aria-label={`Show image ${i + 1}`}
                aria-current={i === current}
                onClick={() => setIndex(i)}
                className={`size-2 shrink-0 rounded-full ${i === current ? 'bg-white' : 'bg-white/40'}`}
              />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
