import { useEffect, useId, useRef, useState } from "react";
import { reverseLocation, searchLocations } from "../services/api";

/**
 * Lagos location autocomplete.
 *
 * value: null | { name, lat, lon, description, source } (a resolved place)
 * text:  what the user typed; a place is only "selected" once picked.
 */
export default function LocationSearch({
  label,
  placeholder,
  value,
  onChange,
  optional = false,
  allowCurrentLocation = false,
}) {
  const [text, setText] = useState(value?.name ?? "");
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [status, setStatus] = useState({ loading: false, message: "" });
  const [locating, setLocating] = useState(false);
  const listId = useId();
  const boxRef = useRef(null);
  const skipNextSearch = useRef(false);

  // Debounced search as the user types.
  useEffect(() => {
    if (skipNextSearch.current) {
      skipNextSearch.current = false;
      return undefined;
    }
    const q = text.trim();
    if (q.length < 2) return undefined;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setStatus({ loading: true, message: "" });
      try {
        const data = await searchLocations(q, { signal: controller.signal });
        setResults(data.results);
        setActive(-1);
        setOpen(true);
        setStatus({
          loading: false,
          message: data.results.length
            ? ""
            : `No Lagos location found for “${q}”. Try an area, road or landmark.`,
        });
      } catch (err) {
        if (err.name === "AbortError") return;
        setStatus({ loading: false, message: err.message });
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [text]);

  // Close the list when clicking elsewhere.
  useEffect(() => {
    const onDown = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  const choose = (place) => {
    skipNextSearch.current = true;
    setText(place.name);
    setResults([]);
    setOpen(false);
    setStatus({ loading: false, message: "" });
    onChange(place);
  };

  const onType = (e) => {
    setText(e.target.value);
    if (e.target.value.trim().length < 2) {
      setResults([]);
      setStatus({ loading: false, message: "" });
    }
    if (value) onChange(null); // typing again un-selects the previous place
  };

  const onKeyDown = (e) => {
    if (!open || !results.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => (i + 1) % results.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => (i <= 0 ? results.length - 1 : i - 1));
    } else if (e.key === "Enter" && active >= 0) {
      e.preventDefault();
      choose(results[active]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  const useCurrentLocation = () => {
    if (!navigator.geolocation) {
      setStatus({ loading: false, message: "Your browser does not support location access." });
      return;
    }
    setLocating(true);
    setStatus({ loading: false, message: "" });
    navigator.geolocation.getCurrentPosition(
      async ({ coords }) => {
        try {
          const place = await reverseLocation(coords.latitude, coords.longitude);
          choose(place);
        } catch (err) {
          setStatus({ loading: false, message: err.message });
        } finally {
          setLocating(false);
        }
      },
      (err) => {
        setLocating(false);
        setStatus({
          loading: false,
          message:
            err.code === err.PERMISSION_DENIED
              ? "Location permission was denied. Search for your location instead."
              : "We couldn't get your current location. Search for it instead.",
        });
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
    );
  };

  return (
    <div className="field location-field" ref={boxRef}>
      <label htmlFor={`${listId}-input`}>
        {label} {optional && <span className="optional">(optional)</span>}
      </label>

      <div className="location-input-wrap">
        <span className="location-icon" aria-hidden="true">📍</span>
        <input
          id={`${listId}-input`}
          type="text"
          autoComplete="off"
          role="combobox"
          aria-expanded={open && results.length > 0}
          aria-controls={listId}
          aria-autocomplete="list"
          placeholder={placeholder}
          value={text}
          onChange={onType}
          onFocus={() => results.length && setOpen(true)}
          onKeyDown={onKeyDown}
        />
        {status.loading && <span className="input-spinner" aria-label="Searching" />}
        {text && !status.loading && (
          <button
            type="button"
            className="clear-button"
            aria-label={`Clear ${label}`}
            onClick={() => {
              setText("");
              setResults([]);
              onChange(null);
            }}
          >
            ×
          </button>
        )}
      </div>

      {open && results.length > 0 && (
        <ul className="suggestions" id={listId} role="listbox">
          {results.map((place, i) => (
            <li
              key={`${place.name}-${place.lat}-${place.lon}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? "active" : ""}
              onMouseDown={(e) => {
                e.preventDefault();
                choose(place);
              }}
              onMouseEnter={() => setActive(i)}
            >
              <strong>{place.name}</strong>
              {place.description && <span>{place.description}</span>}
            </li>
          ))}
        </ul>
      )}

      <div className="field-footer">
        {value ? (
          <span className="field-hint ok">
            ✓ {value.lat.toFixed(4)}, {value.lon.toFixed(4)}
          </span>
        ) : text && !status.message && !status.loading ? (
          <span className="field-hint">Pick a suggestion to confirm the location</span>
        ) : null}
        {status.message && <span className="field-hint error">{status.message}</span>}
        {allowCurrentLocation && (
          <button
            type="button"
            className="link-button"
            onClick={useCurrentLocation}
            disabled={locating}
          >
            {locating ? "Locating…" : "◎ Use my current location"}
          </button>
        )}
      </div>
    </div>
  );
}
