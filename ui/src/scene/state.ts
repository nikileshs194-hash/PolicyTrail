// Mutable scene state shared between the DOM (scroll, pointer) and the WebGL loop.
// Kept outside React so scrolling never triggers re-renders.
export const sceneState = {
  progress: 0, // 0..1 over the whole hero + story scroll
  px: 0, // pointer, -1..1
  py: 0,
  reduced: false,
};

export const STORY_START = 0.13; // hero ends, first speech begins
export const STORY_END = 0.93;

/** Index (0-based) of the speech the story is currently on, or -1 in the hero / outro. */
export function storyIndex(progress: number, count: number): number {
  if (progress < STORY_START - 0.02 || progress > STORY_END + 0.02) return -1;
  const t = (progress - STORY_START) / (STORY_END - STORY_START);
  return Math.min(count - 1, Math.max(0, Math.round(t * (count - 1))));
}
