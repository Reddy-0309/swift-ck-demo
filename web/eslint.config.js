import a11y from "eslint-plugin-jsx-a11y";
import hooks from "eslint-plugin-react-hooks";
import ts from "typescript-eslint";

/** Physical sides break right-to-left layouts. Use ms-, me-, ps-, pe-, start- and end-. */
const PHYSICAL = String.raw`/(^|[\s:!-])(m[lr]|p[lr]|left|right|border-[lr]|rounded-[lrtb][lr]?|text-(left|right)|float-(left|right))-?(\[|\d|px|auto|full|$|\s)/`;
const message = "Use logical properties (ms-, pe-, start-, end-) so right-to-left layouts work.";

export default ts.config(
  { ignores: ["dist", "src/lib/schema.d.ts", "playwright-report", "test-results"] },
  ...ts.configs.strictTypeChecked,
  {
    languageOptions: { parserOptions: { projectService: { allowDefaultProject: ["src/sw.js"] }, tsconfigRootDir: import.meta.dirname } },
  },
  a11y.flatConfigs.strict,
  hooks.configs.flat.recommended,
  {
    rules: {
      "@typescript-eslint/no-confusing-void-expression": ["error", { ignoreArrowShorthand: true }],
      "@typescript-eslint/no-misused-promises": ["error", { checksVoidReturn: { attributes: false } }],
      "@typescript-eslint/restrict-template-expressions": ["error", { allowNumber: true }],
      "no-restricted-globals": [
        "error",
        { name: "localStorage", message: "Tokens and personal data must not be stored in the browser." },
      ],
      "no-restricted-syntax": [
        "error",
        { selector: `JSXAttribute[name.name='className'] Literal[value=${PHYSICAL}]`, message },
        { selector: `JSXAttribute[name.name='className'] TemplateElement[value.raw=${PHYSICAL}]`, message },
        { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: "Render elements." },
      ],
    },
  },
  { files: ["eslint.config.js", "src/sw.js"], ...ts.configs.disableTypeChecked },
);
