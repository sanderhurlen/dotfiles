import { open, showHUD } from "@raycast/api";

export default async function Command() {
  await open("hysj://toggle");
  await showHUD("Opptak vekslet");
}
