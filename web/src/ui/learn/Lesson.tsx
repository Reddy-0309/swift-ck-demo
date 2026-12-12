import type { Block } from "../../lib/lms";
import { embedUrl } from "../../lib/lms";
import { Icon } from "../icons";

/** A native lesson: headings, text, lists, call-outs and video. */
export function LessonView({ blocks }: { blocks: Block[] }) {
  return (
    <div className="lx-lesson">
      {blocks.map((b, i) => {
        switch (b.type) {
          case "heading":
            return <h2 key={i}>{b.text}</h2>;
          case "text":
            return (
              <p key={i}>{b.text}</p>
            );
          case "callout":
            return (
              <aside key={i} className="lx-callout">
                <Icon name="info" size={18} />
                <p>{b.text}</p>
              </aside>
            );
          case "list":
            return (
              <ul key={i}>
                {b.items.map((x, n) => (
                  <li key={n}>{x}</li>
                ))}
              </ul>
            );
          case "video":
            return <VideoBlock key={i} url={b.url} caption={b.caption} />;
        }
      })}
    </div>
  );
}

export function VideoBlock({ url, caption }: { url: string; caption?: string }) {
  const embed = embedUrl(url);
  return (
    <figure className="lx-video">
      {embed?.kind === "iframe" && (
        <iframe src={embed.src} title={caption || "Video"} loading="lazy" allow="fullscreen; picture-in-picture" referrerPolicy="no-referrer" />
      )}
      {embed?.kind === "video" && <video src={embed.src} controls preload="metadata" />}
      {!embed && (
        <a className="btn btn-secondary" href={url} target="_blank" rel="noopener noreferrer">
          <Icon name="play" size={16} />
          Open the video
        </a>
      )}
      {caption && <figcaption>{caption}</figcaption>}
    </figure>
  );
}
