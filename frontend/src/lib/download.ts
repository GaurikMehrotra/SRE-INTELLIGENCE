import { apiFetch, toApiError } from "./api/client";

/** Downloads an authenticated API response as a file (exports are served with Content-Disposition). */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const res = await apiFetch(new Request(path, { method: "GET" }));
  if (!res.ok) throw await toApiError(res, await res.clone().json().catch(() => null));
  const cd = res.headers.get("content-disposition") ?? "";
  const name = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = decodeURIComponent(name);
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
