// Size and complexity ratchet. NOT the lint config: `eslint src --max-warnings 0`
// still runs eslint.config.mjs, unchanged. This one turns on three rules and
// nothing else, so scripts/eslint-ratchet.test.mjs can list today's offenders
// (tools/eslint-ratchet/baseline.json) and fail on a new one. Blank lines and
// comments do not count. Inline eslint-disable comments are ignored here, so a
// suppression cannot hide an offender.
import nextTs from "eslint-config-next/typescript";

const parser = nextTs.find((c) => c.languageOptions?.parser)?.languageOptions.parser;
const count = { skipBlankLines: true, skipComments: true };

export default [
  {
    files: ["**/*.{ts,tsx,js,jsx,mjs}"],
    languageOptions: { parser, parserOptions: { ecmaFeatures: { jsx: true } } },
    linterOptions: { noInlineConfig: true },
    rules: {
      "max-lines": ["error", { max: 500, ...count }],
      "max-lines-per-function": ["error", { max: 200, ...count }],
      complexity: ["error", 20],
    },
  },
];
