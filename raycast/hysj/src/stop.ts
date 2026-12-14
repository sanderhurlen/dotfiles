import { open, showHUD } from "@raycast/api";

export default async function Command() {
  await open("hysj://stop");
  await showHUD("Opptak stoppet");
}
