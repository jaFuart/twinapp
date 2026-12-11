import assert from "node:assert/strict";
import { verificationCode } from "../src/mail-code.ts";

assert.equal(verificationCode("Код подтверждения: 001234", "Код для входа — 001234"), "001234");
assert.equal(verificationCode("", "Your verification code is 13245678."), "13245678");
assert.equal(verificationCode("Ваш заказ 123456", "Стоимость 1500 руб."), null);
assert.equal(verificationCode("Код входа 123456", "Одноразовый код 923409"), null);
for (const value of ["123456789", "1234-56", "1234abc", "1234.56"]) {
  assert.equal(verificationCode("", "Код подтверждения: " + value), null);
}
