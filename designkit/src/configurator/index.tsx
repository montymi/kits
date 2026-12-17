"use client";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import defaults from "./defaults.json";
import { generateTokenCss, validateTokens } from "./format.mjs";
import { PalettePresets } from "./palette-presets";
import type { DesignTokens, ColorMode, ColorKey, PalettePreset } from "./types";
export type { DesignTokens, ColorMode, ColorKey, PalettePreset } from "./types";
export { PalettePresets } from "./palette-presets";
export const defaultTokens: DesignTokens = defaults;

const colorLabels: Record<ColorKey, string> = {
  background: "Background",
  surface: "Surface",
  surfaceAlt: "Alternate surface",
  text: "Text",
  muted: "Muted text",
  primary: "Primary",
  primaryStrong: "Primary hover",
  primaryText: "On primary",
  accent: "Accent",
  accentSurface: "Accent surface",
  border: "Border",
  ring: "Focus ring",
};
const fontChoices = [
  ["Inter, Arial, sans-serif", "Inter"],
  ["Newsreader, Georgia, serif", "Newsreader"],
  ["system-ui, Arial, sans-serif", "System sans"],
  ["Georgia, 'Times New Roman', serif", "System serif"],
];
function ColorField({
  name,
  value,
  onChange,
}: {
  name: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const [previous, setPrevious] = useState(value);
  if (previous !== value) {
    setPrevious(value);
    setDraft(value);
  }
  return (
    <div className="config-color">
      <label>
        <span>{name}</span>
        <input
          type="color"
          value={value}
          aria-label={`${name} color`}
          onChange={(event) => {
            onChange(event.target.value);
            setDraft(event.target.value);
          }}
        />
      </label>
      <input
        className="input"
        aria-label={`${name} hex`}
        value={draft}
        maxLength={7}
        spellCheck={false}
        onChange={(event) => {
          setDraft(event.target.value);
          if (/^#[0-9a-f]{6}$/i.test(event.target.value))
            onChange(event.target.value);
        }}
        onBlur={() => setDraft(value)}
      />
    </div>
  );
}

export interface ConfiguratorProps {
  tokens: DesignTokens;
  onChange: (tokens: DesignTokens) => void;
  baseline?: DesignTokens;
  mode: ColorMode;
  onModeChange: (mode: ColorMode) => void;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  presets?: PalettePreset[];
  title?: string;
  eyebrow?: string;
  description?: ReactNode;
  disabled?: boolean;
  beforeFields?: ReactNode;
  afterFields?: ReactNode;
  exportActions?: ReactNode;
  footer?: ReactNode;
  status?: string;
  onStatus?: (message: string) => void;
  onReset?: () => void;
  /** Inject validated CSS into the document. Set false for a host-owned/scoped preview. */
  preview?: boolean;
}

export function ConfiguratorTrigger({
  onClick,
  badge,
  children = "Customize UI",
}: {
  onClick: () => void;
  badge?: string;
  children?: ReactNode;
}) {
  return (
    <button
      className="config-trigger designkit-configurator-trigger"
      type="button"
      onClick={onClick}
    >
      <svg
        aria-hidden="true"
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
      >
        <path d="M4 7h16M4 17h16" />
        <circle cx="9" cy="7" r="3" fill="var(--surface, #fff)" />
        <circle cx="15" cy="17" r="3" fill="var(--surface, #fff)" />
      </svg>
      {children}
      {badge && <span>{badge}</span>}
    </button>
  );
}

/** Design editing only. Identity, persistence, exports, and publishing are host adapters. */
export function DesignConfigurator({
  tokens,
  onChange,
  baseline = defaultTokens,
  mode,
  onModeChange: changeMode,
  open,
  onOpenChange,
  presets,
  title = "Make it yours.",
  eyebrow = "DESIGN SYSTEM",
  description = "Preview the design, then export the configuration.",
  disabled = false,
  beforeFields,
  afterFields,
  exportActions,
  footer,
  status,
  onStatus,
  onReset,
  preview = true,
}: ConfiguratorProps) {
  const setTokens = (
    next: DesignTokens | ((current: DesignTokens) => DesignTokens),
  ) => onChange(typeof next === "function" ? next(tokens) : next);
  const dialog = useRef<HTMLDialogElement>(null);
  const importInput = useRef<HTMLInputElement>(null);
  const titleId = useId();
  const [message, setMessage] = useState("");
  const setStatus = (text: string) => {
    setMessage(text);
    onStatus?.(text);
  };
  useEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal();
    if (!open && dialog.current?.open) dialog.current.close();
  }, [open]);
  function changeColor(key: ColorKey, value: string) {
    setTokens({ ...tokens, [mode]: { ...tokens[mode], [key]: value } });
    setStatus("Preview updated.");
  }
  async function importTokens(file: File | undefined) {
    if (!file) return;
    try {
      if (file.size > 32768)
        throw Error("Choose a token JSON file under 32 KB.");
      setTokens(validateTokens(JSON.parse(await file.text())));
      setStatus("Design tokens imported.");
    } catch (error) {
      setStatus(
        `Could not import design tokens. ${error instanceof SyntaxError ? "Choose a valid JSON file." : error instanceof Error ? error.message : "Use a valid exported token file."}`,
      );
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(JSON.stringify(tokens, null, "\t"));
      setStatus("JSON copied.");
    } catch {
      setStatus("Clipboard unavailable. Use Download JSON instead.");
    }
  }
  function download() {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(tokens, null, "\t") + "\n"], {
        type: "application/json",
      }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "design-tokens.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
    setStatus("JSON downloaded.");
  }
  function reset() {
    setTokens(structuredClone(baseline));
    onReset?.();
    setStatus("Preview reset to the project settings.");
  }
  return (
    <>
      {preview && (
        <style data-designkit-preview>{generateTokenCss(tokens)}</style>
      )}
      <dialog
        ref={dialog}
        className="designkit-configurator config-panel"
        aria-labelledby={titleId}
        onCancel={() => onOpenChange(false)}
        onClose={() => onOpenChange(false)}
      >
        <header>
          <div>
            <p className="eyebrow">{eyebrow}</p>
            <h2 id={titleId}>{title}</h2>
          </div>
          <button
            className="icon-button config-close"
            type="button"
            aria-label="Close configurator"
            onClick={() => onOpenChange(false)}
          >
            <svg
              aria-hidden="true"
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
            >
              <path d="m6 6 12 12M18 6 6 18" />
            </svg>
          </button>
        </header>
        <fieldset
          className="config-body"
          disabled={disabled}
          aria-label="Website configuration"
        >
          <p className="config-intro">{description}</p>
          <div className="config-tabs" aria-label="Color mode">
            <button
              type="button"
              aria-pressed={mode === "light"}
              onClick={() => changeMode("light")}
            >
              Light
            </button>
            <button
              type="button"
              aria-pressed={mode === "dark"}
              onClick={() => changeMode("dark")}
            >
              Dark
            </button>
          </div>
          <PalettePresets
            tokens={tokens}
            presets={presets}
            onChange={(next) => {
              setTokens(next);
              setStatus(`${next.name} palette applied.`);
            }}
          />
          {beforeFields}
          <fieldset>
            <legend>Colors</legend>
            <div className="config-colors">
              {(Object.keys(colorLabels) as ColorKey[]).map((key) => (
                <ColorField
                  key={`${mode}-${key}`}
                  name={colorLabels[key]}
                  value={tokens[mode][key]}
                  onChange={(value) => changeColor(key, value)}
                />
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend>Typography</legend>
            {(["display", "body"] as const).map((key) => (
              <label className="config-label" key={key}>
                {key === "display" ? "Display font" : "Body font"}
                <select
                  className="input"
                  value={tokens.fonts[key]}
                  onChange={(event) =>
                    setTokens((current) => ({
                      ...current,
                      fonts: { ...current.fonts, [key]: event.target.value },
                    }))
                  }
                >
                  {fontChoices.map(([value, label]) => (
                    <option value={value} key={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </fieldset>
          <fieldset>
            <legend>Layout</legend>
            <label className="config-label">
              Spacing scale
              <input
                type="range"
                aria-label="Spacing scale"
                min=".75"
                max="1.5"
                step=".05"
                value={tokens.spacing["9"] / baseline.spacing["9"]}
                onChange={(event) => {
                  const scale = Number(event.target.value);
                  setTokens((current) => ({
                    ...current,
                    spacing: Object.fromEntries(
                      Object.entries(baseline.spacing).map(([key, value]) => [
                        key,
                        Math.round(value * scale),
                      ]),
                    ) as DesignTokens["spacing"],
                  }));
                }}
              />
            </label>
            <label className="config-label">
              Corner radius
              <input
                type="range"
                aria-label="Corner radius"
                min="0"
                max="28"
                step="2"
                value={tokens.radii.medium}
                onChange={(event) => {
                  const value = Number(event.target.value);
                  setTokens((current) => ({
                    ...current,
                    radii: {
                      small: Math.round(value / 3),
                      medium: value,
                      large: value * 2,
                    },
                  }));
                }}
              />
            </label>
          </fieldset>

          {afterFields}
          <details className="download-options">
            <summary>Import or export</summary>
            <div className="config-actions">
              <button
                type="button"
                className="button button--secondary"
                onClick={() => importInput.current?.click()}
              >
                Import JSON
              </button>
              <input
                type="file"
                className="sr-only"
                tabIndex={-1}
                aria-label="Import design tokens"
                accept=".json,application/json"
                ref={importInput}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  void importTokens(file);
                }}
              />
              {exportActions}
              <button
                type="button"
                className="button button--secondary"
                onClick={download}
              >
                Download JSON
              </button>
              <button
                type="button"
                className="button button--quiet"
                onClick={() => void copy()}
              >
                Copy JSON
              </button>
              <button
                type="button"
                className="button button--quiet"
                onClick={reset}
              >
                Reset preview
              </button>
            </div>
          </details>
        </fieldset>
        {footer}
        <p className="config-status" role="status">
          {status ?? message}
        </p>
      </dialog>
    </>
  );
}
