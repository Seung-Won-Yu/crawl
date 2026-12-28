/** 수집 실행 상태 (/api/pipeline/*). 서버의 dashboard/pipeline_control.py와 짝이다. */
import { isStatic, requestApi, staticPipelineStatus } from "./data-source";

export type PipelineProgress = {
  total: number;
  /** 처리를 마친 기업 (저장하지 않은 것 포함) */
  done: number;
  saved: number;
  contacts: number;
  /** 사람인·비즈노를 읽지 못해 저장하지 않은 기업. 다음 실행에서 다시 시도한다 */
  retry: number;
  error: number;
  statuses: Record<string, number>;
  reasons: Record<string, number>;
  recent: { company: string; status: string; reason: string; at: string }[];
};

export type PipelineRun = {
  run_id: string;
  phase: string;
  running?: boolean;
  dry_run?: boolean;
  limit?: number | null;
  skip_existing?: boolean;
  company_count?: number | null;
  progress?: PipelineProgress | null;
  error?: string | null;
  started_at?: string;
  updated_at?: string;
  finished_at?: string | null;
  log_tail?: string;
};

export type PipelineStatus = {
  running: boolean;
  /** 이 브라우저에서 실행·중지할 수 있는지 (서버를 켠 컴퓨터에서만 가능) */
  can_control: boolean;
  current: PipelineRun | null;
  history: PipelineRun[];
};

export const fetchPipelineStatus = (): Promise<PipelineStatus> =>
  isStatic ? staticPipelineStatus() : requestApi("pipeline/status");

export const startPipeline = (options: {
  limit: number | null;
  dry_run: boolean;
  skip_existing: boolean;
}) =>
  requestApi("pipeline/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options),
  });

export const stopPipeline = () => requestApi("pipeline/stop", { method: "POST" });
