import { Action, ActionPanel, Color, Icon, List, open, showToast, Toast } from "@raycast/api";
import { useEffect, useState } from "react";
import { execFileSync } from "child_process";
import { readFile } from "fs/promises";
import { homedir } from "os";
import { join } from "path";

type Status =
  | { notTranscribed: Record<string, never> }
  | { queued: Record<string, never> }
  | { running: { progress: number } }
  | { done: Record<string, never> }
  | { failed: { message: string } };

interface Recording {
  id: string;
  title: string;
  createdAt: string;
  duration: number;
  audioFileName: string;
  transcriptFileName?: string;
  importedFrom?: string;
  status: Status;
}

/// The folder chosen in Hysj's settings (stored in its preferences), or the default ~/Hysj.
function recordingsDirectory(): string {
  try {
    const value = execFileSync("/usr/bin/defaults", ["read", "no.visense.hysj", "recordingsDirectory"], {
      encoding: "utf8",
    }).trim();
    if (value) return value;
  } catch {
    // Not set: the default folder.
  }
  return join(homedir(), "Hysj");
}

const directory = recordingsDirectory();

async function loadRecordings(): Promise<Recording[]> {
  try {
    return JSON.parse(await readFile(join(directory, "recordings.json"), "utf8")) as Recording[];
  } catch {
    return [];
  }
}

function describe(status: Status): { text: string; color: Color } {
  if ("done" in status) return { text: "Transkribert", color: Color.Green };
  if ("running" in status) return { text: `Transkriberer ${Math.round(status.running.progress * 100)} %`, color: Color.Blue };
  if ("queued" in status) return { text: "I kø", color: Color.Orange };
  if ("failed" in status) return { text: `Feilet: ${status.failed.message}`, color: Color.Red };
  return { text: "Ikke transkribert", color: Color.SecondaryText };
}

function formatDuration(seconds: number): string {
  const total = Math.floor(seconds);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export default function Command() {
  const [recordings, setRecordings] = useState<Recording[] | null>(null);
  useEffect(() => {
    loadRecordings().then(setRecordings);
    const timer = setInterval(() => loadRecordings().then(setRecordings), 2000);
    return () => clearInterval(timer);
  }, []);

  return (
    <List isLoading={recordings === null}>
      {(recordings ?? []).map((recording) => {
        const status = describe(recording.status);
        const transcript = recording.transcriptFileName ? join(directory, recording.transcriptFileName) : undefined;
        return (
          <List.Item
            key={recording.id}
            icon={recording.importedFrom ? Icon.Document : Icon.Waveform}
            title={recording.title}
            subtitle={formatDuration(recording.duration)}
            accessories={[{ tag: { value: status.text, color: status.color } }, { date: new Date(recording.createdAt) }]}
            actions={
              <ActionPanel>
                {transcript && <Action.Open title="Åpne transkripsjon" target={transcript} />}
                {!("done" in recording.status) && !("running" in recording.status) && (
                  <Action
                    title="Start transkribering"
                    icon={Icon.Text}
                    onAction={async () => {
                      await open(`hysj://transcribe?id=${recording.id}`);
                      await showToast({ style: Toast.Style.Success, title: "Sendt til Hysj" });
                    }}
                  />
                )}
                <Action.ShowInFinder path={join(directory, recording.audioFileName)} />
                <Action.Open title="Åpne opptaksmappen" icon={Icon.Folder} target={directory} />
              </ActionPanel>
            }
          />
        );
      })}
    </List>
  );
}
