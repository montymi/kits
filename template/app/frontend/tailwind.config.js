import designSystem from '@montymi/designkit/tailwind-preset';

/**
 * The montymi design system's preset, and nothing of its own: screens use the semantic names only.
 * The kit's own components spell classes too, so Tailwind must read the package, or they ship
 * unstyled: template/contract/test_frontend.py holds the build to it.
 *
 * @type {import('tailwindcss').Config}
 */
export default {
  presets: [designSystem],
  content: [
    './index.html',
    './src/**/*.{ts,tsx}',
    './node_modules/@montymi/designkit/src/**/*.{ts,tsx}',
  ],
};
