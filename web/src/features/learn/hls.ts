import Hls, { type HlsConfig, type Loader, type LoaderCallbacks, type LoaderConfiguration, type LoaderContext, type LoaderStats, LoadStats } from "hls.js/light";
import { send } from "@/lib/api";

/**
 * Playlists come from our API with the access token in a header, never in the address. The parts of
 * the video come from storage with short-lived signed addresses that the playlist holds.
 */
class PlaylistLoader implements Loader<LoaderContext> {
  context: LoaderContext | null = null;
  stats: LoaderStats = new LoadStats();
  private readonly control = new AbortController();

  load(context: LoaderContext, _config: LoaderConfiguration, callbacks: LoaderCallbacks<LoaderContext>) {
    this.context = context;
    const { stats } = this;
    stats.loading.start = performance.now();
    send(new Request(new URL(context.url, location.origin), { signal: this.control.signal })).then(
      async (reply) => {
        const data = await reply.text();
        if (stats.aborted) return;
        if (!reply.ok) {
          callbacks.onError({ code: reply.status, text: reply.statusText }, context, reply, stats);
          return;
        }
        stats.loading.first = stats.loading.end = performance.now();
        stats.loaded = stats.total = data.length;
        callbacks.onSuccess({ url: context.url, data, code: reply.status }, stats, context, reply);
      },
      () => {
        if (!stats.aborted) callbacks.onError({ code: 0, text: "" }, context, null, stats);
      },
    );
  }

  abort() {
    this.stats.aborted = true;
    this.control.abort();
  }

  destroy() {
    this.abort();
  }
}

export const canPlay = () => Hls.isSupported();

export interface Player {
  heights: () => number[];
  /** A height, or 0 to let the connection decide. */
  choose: (height: number) => void;
  stop: () => void;
}

/** ``onRefused`` hears the status when the service no longer allows this playback. */
export function attach(video: HTMLVideoElement, playlist: string, from: number, on: { ready: () => void; refused: (status: number) => void }): Player {
  const hls = new Hls({
    // No worker: the page's policy allows scripts only from its own files.
    enableWorker: false,
    pLoader: PlaylistLoader as unknown as NonNullable<HlsConfig["pLoader"]>,
    startPosition: from,
  });
  let last = 0;
  hls.on(Hls.Events.MANIFEST_PARSED, on.ready);
  hls.on(Hls.Events.ERROR, (_event, data) => {
    const status = data.response?.code ?? 0;
    const signed = data.details === Hls.ErrorDetails.FRAG_LOAD_ERROR && status === 403;
    if (signed && Date.now() - last > 5000) {
      // After a long pause the signed addresses have expired. A new playlist has new ones.
      last = Date.now();
      hls.config.startPosition = video.currentTime;
      hls.loadSource(playlist);
      return;
    }
    if (!data.fatal) return;
    if (data.type === Hls.ErrorTypes.MEDIA_ERROR) hls.recoverMediaError();
    else on.refused(status);
  });
  hls.loadSource(playlist);
  hls.attachMedia(video);
  return {
    heights: () => hls.levels.map((l) => l.height),
    choose: (height) => {
      hls.nextLevel = height === 0 ? -1 : hls.levels.findIndex((l) => l.height === height);
    },
    stop: () => hls.destroy(),
  };
}
