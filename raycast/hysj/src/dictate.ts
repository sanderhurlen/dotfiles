import { closeMainWindow, open, PopToRootType } from "@raycast/api";

// Raycast closes first so the app you were typing in is in front again; Hysj pastes the
// dictated text there when dictation stops (run the command again, or press Hysj's own hotkey).
export default async function Command() {
  await closeMainWindow({ popToRootType: PopToRootType.Immediate });
  await open("hysj://dictate");
}
