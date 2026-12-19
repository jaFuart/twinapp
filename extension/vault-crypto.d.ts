export type VaultKey = { key: CryptoKey; keyId: string };
export type Entry = { value: string; set_at: number };
export type PasswordBox = {
  key_id: string;
  id: string;
  version: number;
  count: number;
  nonce: string;
  ciphertext: string;
};
export function generateVaultKey(): string;
export function encode(bytes: Uint8Array): string;
export function decode(text: string): Uint8Array;
export function importVaultBytes(raw: Uint8Array): Promise<VaultKey>;
export function importVaultKey(text: string): Promise<VaultKey>;
export function encryptHistory(
  key: VaultKey,
  id: string,
  version: number,
  history: Entry[],
): Promise<PasswordBox>;
export function decryptHistory(
  key: VaultKey,
  id: string,
  version: number,
  box: PasswordBox | null,
): Promise<Entry[]>;
export function updatePassword(
  key: VaultKey,
  id: string,
  version: number,
  box: PasswordBox | null,
  password: string,
): Promise<PasswordBox>;

export type SecretBox = Omit<PasswordBox,"count">;
export function sealField(key: VaultKey,id: string,version: number,kind:"login"|"fields",value:string):Promise<SecretBox>;
export function openField(key: VaultKey,id: string,kind:"login"|"fields",box: SecretBox):Promise<string>;
export function readLogin(key: VaultKey,id:string,row:{login_box?:SecretBox;login?:string}):Promise<string>;
