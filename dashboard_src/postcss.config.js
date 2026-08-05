export default {
  plugins: {
    // @import 인라인을 tailwind보다 먼저 수행 → styles/ 분할 파일에서도
    // @apply와 레이어 순서가 단일 파일일 때와 완전히 동일하게 동작한다.
    "postcss-import": {},
    tailwindcss: {},
    autoprefixer: {},
  },
}
