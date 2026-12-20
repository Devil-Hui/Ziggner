import tseslint from '@typescript-eslint/eslint-plugin';
import tsParser from '@typescript-eslint/parser';
import reactHooks from 'eslint-plugin-react-hooks';

export default [
  { ignores: ['dist/**', 'node_modules/**'] },
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: {
      parser: tsParser,
      parserOptions: { ecmaVersion: 'latest', sourceType: 'module', ecmaFeatures: { jsx: true } },
    },
    plugins: { '@typescript-eslint': tseslint, 'react-hooks': reactHooks },
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      // Virtuoso 在 React 19 下容器 0 高不渲染（已证明不可行）；用普通滚动列表。
      'no-restricted-imports': ['error', {
        paths: [
          { name: 'react-virtuoso', message: 'Virtuoso 在 React 19 下不渲染，勿回退。' },
          {
            name: '@/components/admin/common/StatusBadge',
            message: 'StatusBadge 只保留 design-system 实现，旧 common 实现已删除。',
          },
          {
            name: '../../components/admin/common/StatusBadge',
            message: 'StatusBadge 只保留 design-system 实现，旧 common 实现已删除。',
          },
        ],
      }],
      // 界面文案必须走 i18n。历史上 9 个提交（0fc3437 / e34042f / 1eeeaf7 …）
      // 都是漏翻译或 key 写错导致的返工，规则化后这类改动会被 CI 直接拦下。
      // 语言名标签也走 t()（两种语言包里都写「中文 (CN)」），因此无例外。
      'no-restricted-syntax': ['error',
        {
          selector: 'JSXText[value=/[一-鿿]/]',
          message: '界面文案必须用 t() 走 i18n，不要硬编码中文。',
        },
        {
          selector: 'JSXText[value=/[¥￥]/]',
          message: '金额必须走 formatMoney，不要硬编码币种符号。',
        },
        {
          selector: 'JSXAttribute[name.name=/(aria-label|title|placeholder|alt)/] > Literal[value=/[¥￥]/]',
          message: '金额必须走 formatMoney，不要硬编码币种符号。',
        },
        {
          selector: "ConditionalExpression[test.name='isZh'][consequent.type='Literal'][alternate.type='Literal']",
          message: '不要用 isZh 三元直接写双语文案，统一用 t(key)。',
        },
        {
          selector: "ConditionalExpression[test.name='isZh'][consequent.type='TemplateLiteral'][alternate.type='TemplateLiteral']",
          message: '不要用 isZh 三元直接写双语模板文案，统一用 t(key, params)。',
        },
      ],
      'no-undef': 'off',
      'no-unused-vars': 'off',
      '@typescript-eslint/no-explicit-any': 'off',
    },
  },
];
