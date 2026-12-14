import { open, showHUD } from "@raycast/api";

export default async function Command() {
  await open("hysj://record");
  await showHUD("Opptak startet");
}
