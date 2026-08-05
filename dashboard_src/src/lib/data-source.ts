export const isStaticDataMode =
  import.meta.env.VITE_DATA_MODE === "static" || import.meta.env.MODE === "static";

const apiBaseUrl = String(import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

/** GitHub Pages처럼 하위 경로에 배포될 수 있으므로 BASE_URL을 붙여 준다 */
function publicUrl(path: string) {
  const base = import.meta.env.BASE_URL.endsWith("/")
    ? import.meta.env.BASE_URL
    : `${import.meta.env.BASE_URL}/`;
  return `${base}${path.replace(/^\//, "")}`;
}

function staticUrl(path: string) {
  return publicUrl(`static-data/${path.replace(/^\//, "")}`);
}

export function heroVideoUrl(filename: string) {
  return publicUrl(`hero/${filename}`);
}

export function dashboardDataUrl() {
  return isStaticDataMode
    ? staticUrl("dashboard-data.json")
    : `${apiBaseUrl}/api/dashboard-data`;
}

export function financialManifestUrl() {
  return staticUrl("financial-manifest.json");
}

export function financialShardUrl(filename: string) {
  return staticUrl(filename);
}

export function financialHistoryApiUrl(crno: string) {
  return `${apiBaseUrl}/api/companies/${encodeURIComponent(crno)}/financial-history`;
}

export function statsUrl() {
  return `${apiBaseUrl}/api/stats`;
}

export function companiesUrl(search: URLSearchParams) {
  return `${apiBaseUrl}/api/companies?${search.toString()}`;
}
