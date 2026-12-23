/** The text fields of a form by name. Uncontrolled inputs keep slow phones responsive. */
export function formValues(form: HTMLFormElement): Record<string, string | undefined> {
  const out: Record<string, string> = {};
  for (const [name, value] of new FormData(form)) {
    if (typeof value === "string") out[name] = value;
  }
  return out;
}

/** The ticked boxes that share a name. */
export function ticked(form: HTMLFormElement, name: string): string[] {
  return new FormData(form).getAll(name).filter((v) => typeof v === "string");
}
