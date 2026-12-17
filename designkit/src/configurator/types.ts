export type ColorMode = "light" | "dark";
export type ColorKey =
  | "background"
  | "surface"
  | "surfaceAlt"
  | "text"
  | "muted"
  | "primary"
  | "primaryStrong"
  | "primaryText"
  | "accent"
  | "accentSurface"
  | "border"
  | "ring";
export type Palette = Record<ColorKey, string>;
export interface DesignTokens {
  name: string;
  inspiration: string;
  fonts: { body: string; display: string };
  spacing: Record<"1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9", number>;
  radii: { small: number; medium: number; large: number };
  light: Palette;
  dark: Palette;
}
export type PalettePreset = Pick<
  DesignTokens,
  "name" | "inspiration" | "light" | "dark"
>;
