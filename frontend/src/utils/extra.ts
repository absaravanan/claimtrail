export function extractJsonObject(str: string): Record<string, unknown> {
  const start = str?.indexOf('{');
  const end = str?.lastIndexOf('}');
  if (start === -1 || end === -1 || end <= start) return {};
  try {
    const jsonSubstring = str.substring(start, end + 1);
    return JSON.parse(jsonSubstring);
  } catch {
    return {};
  }
}

export const extractUrls = (text = ''): string[] => {
  const allUrls: string[] = [];

  const fileStoreBasePattern =
    /https?:\/\/[^\s<>"{}|\\^`[\]]*\/file-stores\/download\/\d+\//g;
  let baseMatch;
  while ((baseMatch = fileStoreBasePattern.exec(text)) !== null) {
    const baseUrl = baseMatch[0];
    const remainingText = text.slice(baseMatch.index + baseUrl.length);
    const filenameMatch = remainingText.match(
      /^([^<>"{}|\\^`[\]\n\r]+\.[a-zA-Z0-9]+)(?=\s*[.\s]|$)/,
    );
    if (filenameMatch) {
      const fullUrl = baseUrl + filenameMatch[1].trim();
      allUrls.push(fullUrl);
    }
  }

  const markdownLinkPattern =
    /\[([^\]]+)]\((https?:\/\/.*?\.(?:jpg|jpeg|png|gif|pdf|txt|doc|docx|csv|xls|xlsx|mp4|mov|avi|mkv|webm|mp3|wav|ogg|json|xml|sql|zip|rar|tar|gz|bmp|svg|webp))\)/g;
  let markdownMatch;
  while ((markdownMatch = markdownLinkPattern.exec(text)) !== null) {
    const url = markdownMatch[2];
    const isAlreadyCaptured = allUrls.some(
      (capturedUrl) => capturedUrl.includes(url) || url.includes(capturedUrl),
    );
    if (!isAlreadyCaptured) {
      allUrls.push(url);
    }
  }

  const standardUrlPattern =
    /https?:\/\/[^\s<>"{}|\\^`[\]()]+(?=[\s.,;:!?)\]]*(?:\s|$))/g;
  const standardUrls =
    typeof text === 'string' ? text.match(standardUrlPattern) || [] : [];
  standardUrls.forEach((url) => {
    const isAlreadyCaptured = allUrls.some(
      (capturedUrl) =>
        capturedUrl.includes(url) ||
        url.includes(capturedUrl) ||
        text.includes(`](${url})`),
    );
    if (!isAlreadyCaptured) {
      allUrls.push(url);
    }
  });

  const uniqueUrls = Array.from(new Set(allUrls));
  return uniqueUrls.map((url) => url.replace(/[.,;:!?)\]]+$/, ''));
};

export const isVideoFile = (url: string, fileExtension?: string): boolean => {
  const videoExtensions = ['.mp4', '.mov', '.avi', '.mkv', '.webm'];
  const ext = fileExtension?.toLowerCase() || url.toLowerCase();
  return videoExtensions.some((vidExt) => ext.includes(vidExt));
};

export const isAudioFile = (url: string, fileExtension?: string): boolean => {
  const audioExtensions = ['.mp3', '.wav', '.ogg'];
  const ext = fileExtension?.toLowerCase() || url.toLowerCase();
  return audioExtensions.some((audExt) => ext.includes(audExt));
};

export const getFilenameFromUrl = (url: string): string => {
  try {
    const urlObj = new URL(url);
    const pathname = urlObj.pathname;
    const filename = pathname.split('/').pop() || 'file';
    return decodeURIComponent(filename);
  } catch {
    return 'file';
  }
};

export function getInitials(name?: string): string {
  if (!name) return '?';
  return name
    .split(' ')
    .filter(Boolean)
    .map((w) => w[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}
