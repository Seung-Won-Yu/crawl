/** 연결 설정과 자료 준비 (/api/settings, /api/prepare). 서버의 dashboard/settings.py와 짝이다. */
import { requestApi } from "./data-source";

/** 비밀번호와 키는 서버가 돌려주지 않는다. 들어 있는지만 알 수 있다 */
export type Settings = {
  values: { host: string; port: string; database: string };
  password_set: boolean;
  api_key_set: boolean;
  /** 자바스크립트로 그려지는 홈페이지를 읽을 Chrome·Edge가 있는지 */
  browser_found: boolean;
};

export type DataCount = { count: number; date: string };

export type DatabaseCheck = {
  state: "no_password" | "unreachable" | "refused" | "not_prepared" | "accounts" | "ready";
  message: string;
  /** PostgreSQL이 준 원래 이유 */
  detail: string;
  /** DB 준비와 재무 적재에 쓰는 관리 계정으로 접속되는지 */
  admin_ok: boolean;
  counts: Record<"companies" | "finance" | "contacts", DataCount> | null;
};

export type KeyCheck = { name: string; page: string; ok: boolean; message: string; detail: string };

export type StepName = "database" | "companies" | "finance";

export type PrepareRun = {
  run_id: string;
  step: StepName;
  phase: string;
  running: boolean;
  /** 지금 하고 있는 부분의 이름 */
  part: string;
  completed: number;
  commands: number;
  progress: { label: string; done: number; total: number } | null;
  error: string | null;
  started_at: string;
  updated_at: string;
  finished_at: string | null;
  log_tail?: string;
};

export type PrepareStatus = {
  current: PrepareRun | null;
  /** skip이 0보다 크면 다시 실행할 때 그만큼 건너뛴다 */
  steps: Record<StepName, { label: string; last: PrepareRun | null; skip: number }>;
  /** 연락처 수집이 도는 중에는 자료를 바꾸지 않는다 */
  crawling: boolean;
};

const post = <T>(path: string, body: object = {}) =>
  requestApi<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const fetchSettings = () => requestApi<Settings>("settings");
export const saveSettings = (values: Record<string, string>) => post<Settings>("settings", values);
export const checkDatabase = () => requestApi<DatabaseCheck>("settings/database");
export const checkApiKey = () => post<{ services: KeyCheck[] }>("settings/check-key");
export const fetchPrepareStatus = () => requestApi<PrepareStatus>("prepare/status");
export const startPrepare = (step: StepName, resetPasswords = false) =>
  post("prepare/run", { step, reset_passwords: resetPasswords });
export const stopPrepare = () => post("prepare/stop");
