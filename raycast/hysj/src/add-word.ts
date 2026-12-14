import { LaunchProps, open, showHUD } from "@raycast/api";

export default async function Command(props: LaunchProps<{ arguments: { word: string } }>) {
  const word = props.arguments.word.trim();
  if (!word) return;
  await open(`hysj://vocabulary?add=${encodeURIComponent(word)}`);
  await showHUD(`«${word}» lagt til i ordlisten`);
}
