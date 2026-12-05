/**
 * Data access for the welcome screen route.
 *
 * Every write answers the whole screen, so each one replaces the cached admin
 * read with its answer rather than asking again, and marks the public read
 * stale for whatever draws the Lectern in this browser.
 */

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useGetLibraryProfile } from "../../../api/generated/endpoints/library/library";
import {
  getGetWelcomeScreenQueryKey,
  getGetWelcomeSettingsQueryKey,
  useAddWelcomeImage,
  useGetWelcomeSettings,
  useOrderWelcomeImages,
  useRecropWelcomeImage,
  useRemoveWelcomeImage,
  useSetWelcomeSettings,
} from "../../../api/generated/endpoints/welcome/welcome";
import type {
  LibraryProfile,
  WelcomeScreen,
  WelcomeSettings,
} from "../../../api/generated/model";
import type { Crop } from "../../../lib/welcomeFrame";

/** The name the shrunk bytes are sent under; the server sniffs, never trusts it. */
const UPLOAD_NAME = "welcome.jpg";

export interface UseWelcomeResult {
  /** The settings and the images in order; `undefined` until they load. */
  screen: WelcomeScreen | undefined;
  /** The name and hours the overlay shows, read from Settings, Library. */
  profile: LibraryProfile | undefined;
  /** A screen that would not load. */
  loadError: unknown;
  /** The latest write's refusal, or null once a later write starts. */
  writeError: unknown;
  isWriting: boolean;
  saveSettings: (settings: WelcomeSettings) => void;
  /** Upload the bytes and the crop in one request; `onDone` once it is stored. */
  add: (jpeg: Blob, crop: Crop, onDone: () => void) => void;
  /** Replace a saved image's crop. Sends no bytes. */
  recrop: (token: string, crop: Crop, onDone: () => void) => void;
  remove: (token: string) => void;
  /** Every token once, in the new order. */
  reorder: (tokens: string[]) => void;
}

/**
 * The welcome screen as an admin edits it. `enabled` is false for a member and
 * in a household, so neither asks a route that would refuse them.
 */
export function useWelcome(enabled: boolean): UseWelcomeResult {
  const queryClient = useQueryClient();
  const screen = useGetWelcomeSettings({ query: { enabled } });
  const profile = useGetLibraryProfile({ query: { enabled } });
  const stored = {
    mutation: {
      onSuccess: (answer: WelcomeScreen) => {
        queryClient.setQueryData(getGetWelcomeSettingsQueryKey(), answer);
        void queryClient.invalidateQueries({
          queryKey: getGetWelcomeScreenQueryKey(),
        });
      },
    },
  };
  const settings = useSetWelcomeSettings(stored);
  const adding = useAddWelcomeImage(stored);
  const cropping = useRecropWelcomeImage(stored);
  const removing = useRemoveWelcomeImage(stored);
  const ordering = useOrderWelcomeImages(stored);
  const writes = { settings, adding, cropping, removing, ordering };
  // **Only the latest write's error is shown.** TanStack keeps a mutation's
  // error until that same mutation runs again, so reading every write would
  // keep a refused upload's banner over each later save that succeeded.
  const [latest, setLatest] = useState<keyof typeof writes | null>(null);

  return {
    screen: screen.data,
    profile: profile.data,
    loadError: screen.error,
    writeError: latest === null ? null : (writes[latest].error ?? null),
    isWriting: Object.values(writes).some((write) => write.isPending),
    saveSettings: (data) => {
      setLatest("settings");
      settings.mutate({ data });
    },
    add: (jpeg, crop, onDone) => {
      setLatest("adding");
      adding.mutate(
        {
          data: {
            file: new File([jpeg], UPLOAD_NAME, { type: jpeg.type }),
            ...crop,
          },
        },
        { onSuccess: onDone },
      );
    },
    recrop: (token, crop, onDone) => {
      setLatest("cropping");
      cropping.mutate({ token, data: crop }, { onSuccess: onDone });
    },
    remove: (token) => {
      setLatest("removing");
      removing.mutate({ token });
    },
    reorder: (tokens) => {
      setLatest("ordering");
      ordering.mutate({ data: { tokens } });
    },
  };
}
