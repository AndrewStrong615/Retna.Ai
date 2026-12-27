// Days on a note for work or school, counted in calendar days of the clinic ("YYYY-MM-DD"): never through a time of day, which moves with the time zone.
export const addDays = (day: string, n: number) => { const [y, m, d] = day.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10); };
export const monthDay = (day: string) => new Date(day + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" });
