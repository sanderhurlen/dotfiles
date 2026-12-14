import { getSelectedFinderItems, open, showHUD } from "@raycast/api";

const supported = /\.(m4a|mp3|wav|aiff?|caf|aac|flac|mp4|m4v|mov)$/i;

export default async function Command() {
  let paths: string[] = [];
  try {
    paths = (await getSelectedFinderItems()).map((item) => item.path).filter((path) => supported.test(path));
  } catch {
    // Finder is not frontmost or nothing is selected.
  }
  if (paths.length === 0) {
    await showHUD("Velg en lyd- eller videofil i Finder først");
    return;
  }
  const query = paths.map((path) => `path=${encodeURIComponent(path)}`).join("&");
  await open(`hysj://import?${query}`);
  await showHUD(paths.length === 1 ? "Sendt til Hysj for transkribering" : `${paths.length} filer sendt til Hysj`);
}
