/** Types for profile-seal.js, which is plain JavaScript so that a page with no build can use it. */
export interface Screen {
  target: string;
  name: string;
  on: boolean;
}
export interface ScreenWords {
  title: string;
  ready: string;
  opening: string;
  following: string;
  failed: string;
  apps: string;
}
export function readSeal(text: unknown): { form: string; colour: string; mark: string } | null;
export function defineProfileSeal(): void;
/** The member's TVs that are on; empty for anyone without one. */
export function findScreens(): Promise<Screen[]>;
/** What a hold does: offers the TVs that are on, or else calls `goHome` at once. */
export function holdSeal(anchor: HTMLElement, goHome: () => void, words?: Partial<ScreenWords>): Promise<void>;
export function isFollowed(): boolean;
export function onFollowed(listener: () => void): () => void;
/** For an app whose address does not say what is on the screen: the address that does, or null. */
export function setScreenPlace(url: string | null): void;
