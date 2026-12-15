import type { VaultKey } from "./vault-crypto.js";

export type WrappedKey = {
  v: 1;
  keyId: string;
  salt: string;
  nonce: string;
  ciphertext: string;
};
export function wrapVaultKey(
  rawKey: string,
  password: string,
  context: string,
): Promise<WrappedKey>;
export function unwrapVaultKey(
  record: unknown,
  password: string,
  context: string,
): Promise<VaultKey>;
