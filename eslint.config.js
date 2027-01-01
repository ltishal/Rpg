// Alpha 7.8.0: ESLint для static/*.js без сборщика.
//
// Что стережём: no-unsanitized/property и no-unsanitized/method — в app.js
// 30+ мест с innerHTML, и все они строятся шаблонными строками. Сейчас это
// безопасно, потому что данные проходят через esc(...); правило не даст
// забыть про esc при следующей правке. esc() объявлен в списке escape-методов
// плагина: выражение, обёрнутое в esc(), считается очищенным.
const noUnsanitized = require("eslint-plugin-no-unsanitized");

module.exports = [
  {
    files: ["static/**/*.js"],
    plugins: { "no-unsanitized": noUnsanitized },
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "script",
      // Браузерные глобалы, которые реально есть в коде; no-undef не включаем —
      // полный список даёт пакет globals, без сборки он не нужен.
    },
    rules: {
      "no-unsanitized/property": ["error", { escape: { methods: ["esc"] } }],
      "no-unsanitized/method": "error",
      "no-unused-vars": ["warn", { args: "none", caughtErrors: "none" }],
      "no-const-assign": "error",
      "no-dupe-keys": "error",
      "no-redeclare": "error",
    },
  },
];
