import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { pageImage } from "./api";
import type { Place, Target } from "./places";
import type { BBox, DocumentView } from "./types";

const ZOOMS = [1, 1.5, 2, 2.5, 3];
const FLASH_MS = 2000;
/** On a phone a whole page is too small to read, so it opens larger. */
const firstZoom = () => (window.innerWidth < 600 ? 2.5 : 1);

interface Props {
  filing: DocumentView;
  page: number;
  places: Place[];
  target: Target | null;
}

/** Percentages of the page plus a few pixels around, so the box is right at any size. */
function boxStyle({ x0, y0, x1, y1 }: BBox) {
  const percent = (fraction: number) => `${fraction * 100}%`;
  return {
    left: `calc(${percent(x0)} - var(--box-pad))`,
    top: `calc(${percent(y0)} - var(--box-pad))`,
    width: `calc(${percent(x1 - x0)} + 2 * var(--box-pad))`,
    height: `calc(${percent(y1 - y0)} + 2 * var(--box-pad))`,
  };
}

export function PageViewer({ filing, page, places, target }: Props) {
  const image = pageImage(filing.id, page);
  const frame = useRef<HTMLDivElement>(null);
  const keepCentre = useRef<{ x: number; y: number } | null>(null);
  const [zoom, setZoom] = useState(firstZoom);
  const [loaded, setLoaded] = useState("");
  const [failed, setFailed] = useState("");
  const [flash, setFlash] = useState<Target | null>(null);
  const ready = loaded === image;

  // The matching printed line is not part of the sum, so its box shows only when it is opened.
  const here = places.filter(
    (place) =>
      place.page === page && (place.kind !== "match" || target?.ids.includes(place.id)),
  );
  const chosen = here.filter((place) => target?.ids.includes(place.id));

  // Scroll to the first chosen box, then outline it for a moment.
  useEffect(() => {
    const view = frame.current;
    if (!view || !ready) return;
    const box = view.querySelector('[data-chosen="true"]')?.getBoundingClientRect();
    if (!target || !box) {
      view.scrollTo(0, 0);
      return;
    }
    const area = view.getBoundingClientRect();
    const across = Math.max(0, (area.width - box.width) / 2);
    const down = Math.max(0, (area.height - box.height) / 2);
    view.scrollBy(box.left - area.left - across, box.top - area.top - down);
    setFlash(target);
    const timer = setTimeout(() => setFlash(null), FLASH_MS);
    return () => clearTimeout(timer);
  }, [target, ready]);

  // Zooming keeps the middle of the view in the middle.
  useLayoutEffect(() => {
    const view = frame.current;
    const centre = keepCentre.current;
    if (!view || !centre) return;
    view.scrollLeft = centre.x * view.scrollWidth - view.clientWidth / 2;
    view.scrollTop = centre.y * view.scrollHeight - view.clientHeight / 2;
    keepCentre.current = null;
  }, [zoom]);

  function changeZoom(steps: number) {
    const next = ZOOMS[ZOOMS.indexOf(zoom) + steps];
    const view = frame.current;
    if (!next || !view) return;
    keepCentre.current = {
      x: (view.scrollLeft + view.clientWidth / 2) / view.scrollWidth,
      y: (view.scrollTop + view.clientHeight / 2) / view.scrollHeight,
    };
    setZoom(next);
  }

  return (
    <section className="viewer" aria-label="The filing">
      <div className="viewer-bar">
        <p>
          <strong>
            Page {page} of {filing.pdf_pages} (printed {page - filing.printed_offset})
          </strong>
          <span className="credit">
            {filing.company},{" "}
            <a href={filing.source_url} target="_blank" rel="noreferrer">
              {filing.title}
            </a>
          </span>
        </p>
        <div className="zoom" role="group" aria-label="Zoom">
          <button
            type="button"
            className="button"
            aria-label="Zoom out"
            aria-disabled={zoom === ZOOMS[0]}
            onClick={() => changeZoom(-1)}
          >
            −
          </button>
          <span aria-live="polite">{zoom * 100}%</span>
          <button
            type="button"
            className="button"
            aria-label="Zoom in"
            aria-disabled={zoom === ZOOMS.at(-1)}
            onClick={() => changeZoom(1)}
          >
            +
          </button>
        </div>
      </div>
      <p className="caption" role="status">
        {chosen.length > 0 && `Showing ${chosen.map((place) => place.caption).join("; ")}`}
        {chosen.some((place) => !place.bbox) && ". The exact place on the page is not known"}
      </p>
      {failed === image ? (
        <p className="card">
          There is no image of this page.{" "}
          <a href={`${filing.source_url}#page=${page}`} target="_blank" rel="noreferrer">
            Open the filing itself
          </a>
        </p>
      ) : (
        // It can be focused so that the arrow keys scroll the page.
        <div className="frame" ref={frame} tabIndex={0} role="region" aria-label="Page image">
          <div className="paper" style={{ width: `${zoom * 100}%` }}>
            <img
              key={image}
              src={image}
              alt={`Page ${page} of ${filing.company}, ${filing.title}`}
              onLoad={() => setLoaded(image)}
              onError={() => setFailed(image)}
            />
            {ready &&
              here.map(
                (place) =>
                  place.bbox && (
                    <div
                      key={place.id}
                      className={`box box-${place.kind}`}
                      data-id={place.id}
                      data-chosen={target?.ids.includes(place.id)}
                      data-flash={flash === target && target?.ids.includes(place.id)}
                      style={boxStyle(place.bbox)}
                    />
                  ),
              )}
          </div>
        </div>
      )}
    </section>
  );
}
