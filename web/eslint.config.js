import js from '@eslint/js';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';
import tseslint from 'typescript-eslint';

// Plan 15: every text a person reads comes from the locale files. This rule refuses words written
// straight into the markup: as text between tags, as a string in braces between tags, or as the
// value of an attribute that is read out or shown.
const SPOKEN = new Set(['alt', 'title', 'placeholder', 'aria-label', 'aria-description', 'label']);
const hasWords = (text) => /\p{L}{2,}/u.test(text);
const noLiteralText = {
  meta: { type: 'problem', schema: [], messages: { literal: 'Text "{{text}}" belongs in the locale files: use t().' } },
  create(context) {
    const report = (node, text) =>
      hasWords(text) && context.report({ node, messageId: 'literal', data: { text: text.trim().slice(0, 40) } });
    const strings = (node) => {
      if (node.type === 'Literal' && typeof node.value === 'string') report(node, node.value);
      else if (node.type === 'TemplateLiteral') node.quasis.forEach((part) => report(part, part.value.cooked ?? ''));
      else if (node.type === 'ConditionalExpression') [node.consequent, node.alternate].forEach(strings);
      else if (node.type === 'LogicalExpression') [node.left, node.right].forEach(strings);
    };
    return {
      JSXText: (node) => report(node, node.value),
      JSXExpressionContainer(node) {
        const parent = node.parent;
        const shown =
          parent.type === 'JSXElement' ||
          parent.type === 'JSXFragment' ||
          (parent.type === 'JSXAttribute' && SPOKEN.has(String(parent.name.name)));
        if (shown) strings(node.expression);
      },
      JSXAttribute(node) {
        if (SPOKEN.has(String(node.name.name)) && node.value?.type === 'Literal') report(node.value, String(node.value.value));
      },
    };
  },
};

export default tseslint.config(
  { ignores: ['dist', 'dist-new', 'coverage', 'src/api/schema.d.ts'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  reactHooks.configs.flat.recommended,
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: { globals: globals.browser },
  },
  {
    files: ['scripts/**', 'e2e/**', '*.config.ts'],
    languageOptions: { globals: globals.node },
  },
  {
    files: ['src/**/*.tsx'],
    ignores: ['src/**/*.test.tsx', 'src/test/**'],
    plugins: { local: { rules: { 'no-literal-text': noLiteralText } } },
    rules: { 'local/no-literal-text': 'error' },
  },
  {
    // a link of the router's own would lead out of the portal in which its page is shown
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/components/Link.tsx'],
    rules: {
      'no-restricted-imports': [
        'error',
        { paths: [{ name: 'react-router', importNames: ['Link', 'NavLink', 'useNavigate'], message: 'Take Link, NavLink and useGo from components/Link.' }] },
      ],
    },
  },
);
