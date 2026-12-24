/** Opened by the desktop app (?app=1): it floats this whole window small and on top. */
export const IN_APP = new URLSearchParams(location.search).has('app');

/** The current camera frame as a JPEG data URL, or null when Vision mode is off. */
export const visionFrame: { grab: () => string | null } = { grab: () => null };
