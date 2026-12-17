import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DesignConfigurator, defaultTokens } from "../src/configurator";
import {
  generateTokenCss,
  validateTokens,
} from "../src/configurator/format.mjs";
import type { ColorMode, DesignTokens } from "../src/configurator/types";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
});

function Host({ preview = true }: { preview?: boolean }) {
  const [tokens, setTokens] = useState(structuredClone(defaultTokens));
  const [mode, setMode] = useState<ColorMode>("light");
  const [open, setOpen] = useState(true);
  return (
    <>
      <div data-testid="tokens">{JSON.stringify(tokens)}</div>
      <DesignConfigurator
        tokens={tokens}
        onChange={setTokens}
        mode={mode}
        onModeChange={setMode}
        open={open}
        onOpenChange={setOpen}
        preview={preview}
        beforeFields={
          <label>
            Project name
            <input defaultValue="Example" />
          </label>
        }
        exportActions={<button type="button">Save with host</button>}
        footer={<p>Host publishing controls</p>}
      />
    </>
  );
}
const current = () =>
  JSON.parse(screen.getByTestId("tokens").textContent!) as DesignTokens;
const upload = (value: unknown, size?: number) => {
  const file = new File([JSON.stringify(value)], "design.json", {
    type: "application/json",
  });
  // jsdom's File has no text() method.
  Object.defineProperty(file, "text", {
    value: async () => JSON.stringify(value),
  });
  if (size) Object.defineProperty(file, "size", { value: size });
  fireEvent.change(screen.getByLabelText("Import design tokens"), {
    target: { files: [file] },
  });
};

describe("the portable configurator", () => {
  it("edits both themes, typography and layout, while retaining host controls", async () => {
    const user = userEvent.setup();
    render(<Host />);
    fireEvent.change(screen.getByLabelText("Primary hex"), {
      target: { value: "#123456" },
    });
    expect(current().light.primary).toBe("#123456");
    await user.click(screen.getByRole("button", { name: /^Dark$/ }));
    fireEvent.change(screen.getByLabelText("Primary color"), {
      target: { value: "#654321" },
    });
    expect(current().dark.primary).toBe("#654321");
    await user.selectOptions(
      screen.getByLabelText("Body font"),
      "system-ui, Arial, sans-serif",
    );
    fireEvent.change(screen.getByLabelText("Spacing scale"), {
      target: { value: "1.2" },
    });
    fireEvent.change(screen.getByLabelText("Corner radius"), {
      target: { value: "20" },
    });
    const before = current();
    const presets = screen.getAllByRole("button", {
      name: /^Apply .+ palette$/,
    });
    await user.click(presets[1]);
    expect(current().fonts).toEqual(before.fonts);
    expect(current().spacing).toEqual(before.spacing);
    expect(current().radii).toEqual(before.radii);
    expect(screen.getByLabelText("Project name")).toHaveValue("Example");
    expect(screen.getByText("Host publishing controls")).toBeVisible();
    expect(
      document.querySelector("[data-designkit-preview]"),
    ).toHaveTextContent("--primary:");
    await user.click(
      screen.getByRole("button", { name: "Close configurator" }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("imports validated JSON, refuses invalid or oversized files and resets the baseline", async () => {
    const user = userEvent.setup();
    render(<Host preview={false} />);
    const imported = structuredClone(defaultTokens);
    imported.light.primary = "#123456";
    upload(imported);
    await waitFor(() => expect(current()).toEqual(imported));
    upload({
      ...imported,
      fonts: { ...imported.fonts, body: "url(https://example.test)" },
    });
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("Could not import"),
    );
    expect(current()).toEqual(imported);
    upload(defaultTokens, 32769);
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("under 32 KB"),
    );
    expect(current()).toEqual(imported);
    expect(document.querySelector("[data-designkit-preview]")).toBeNull();
    await user.click(screen.getByText("Import or export"));
    expect(
      screen.getByRole("button", { name: "Save with host" }),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Reset preview" }));
    expect(current()).toEqual(defaultTokens);
  });

  it("copies the portable token document without adding host data", async () => {
    const user = userEvent.setup();
    const write = vi.spyOn(navigator.clipboard, "writeText");
    render(<Host />);
    await user.click(screen.getByText("Import or export"));
    await user.click(screen.getByRole("button", { name: "Copy JSON" }));
    expect(JSON.parse(write.mock.calls[0][0])).toEqual(defaultTokens);
    expect(screen.getByRole("status")).toHaveTextContent("JSON copied.");
  });
});

describe("portable tokens", () => {
  it("preserves the original template CSS format and returns an independent token copy", () => {
    const tokens = validateTokens(defaultTokens);
    expect(tokens).not.toBe(defaultTokens);
    expect(generateTokenCss(tokens)).toMatchSnapshot();
  });

  it.each([
    (t: DesignTokens) => {
      t.light.primary = "red; background: url(https://example.test)";
    },
    (t: DesignTokens) => {
      t.spacing["2"] = -1;
    },
    (t: DesignTokens) => {
      t.radii.large = 1;
    },
    (t: DesignTokens) => {
      Object.assign(t, { filename: "../../outside.css" });
    },
  ])("rejects invalid token documents before generating CSS", (mutate) => {
    const invalid = structuredClone(defaultTokens);
    mutate(invalid);
    expect(() => generateTokenCss(invalid)).toThrow();
  });
});
