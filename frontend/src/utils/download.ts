import { resolveApiAssetUrl } from '../api/client';
import { getFilenameFromUrl } from './extra';

export async function downloadAsset(url: string, fallbackName = 'file') {
  const resolvedUrl = resolveApiAssetUrl(url);
  const response = await fetch(resolvedUrl);
  const blob = await response.blob();
  const blobUrl = window.URL.createObjectURL(blob);
  const anchor = document.createElement('a');

  anchor.href = blobUrl;
  anchor.download = getFilenameFromUrl(resolvedUrl) || fallbackName;
  anchor.click();

  window.URL.revokeObjectURL(blobUrl);
}
