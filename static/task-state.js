"use strict";

// One account-local snapshot; date-only deadlines follow the viewer's calendar.
(() => {
  const localDay = (date = new Date()) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  const matches = (task, view, today) => {
    if (view === "completed") return task.status === "completed";
    if (view === "all") return true;
    if (task.status !== "open") return false;
    if (view === "open") return true;
    if (!task.due_date) return false;
    if (view === "today") return task.due_date === today;
    return view === "upcoming" ? task.due_date > today : task.due_date < today;
  };
  function create({ fetchTasks, onChange = () => {}, now = () => new Date(), ttl = 60000 }) {
    let tasks = null, refreshedAt = 0, version = 0, pending = null;
    const select = (view, query = "") => {
      const today = localDay(now());
      const text = query.trim().toLowerCase();
      return (tasks || []).filter(task => matches(task, view, today) && (!text ||
        [task.title, task.description, task.project].some(value => (value || "").toLowerCase().includes(text))));
    };
    function refresh(force = false) {
      if (force) { version += 1; refreshedAt = 0; }
      if (pending) return force ? pending.catch(() => null).then(() => refresh()) : pending;
      const age = now().getTime() - refreshedAt;
      if (tasks && refreshedAt && age >= 0 && age < ttl) return Promise.resolve(tasks);
      const startedVersion = version;
      pending = Promise.resolve().then(fetchTasks).then(result => {
        if (!Array.isArray(result)) throw new Error("Invalid task snapshot");
        if (startedVersion === version) {
          tasks = [...result].sort((a, b) => {
            const dateOrder = (a.due_date || "9999").localeCompare(b.due_date || "9999");
            return dateOrder || (b.created_at || "").localeCompare(a.created_at || "");
          });
          refreshedAt = now().getTime();
          onChange();
        }
        return tasks;
      }).finally(() => { pending = null; });
      return pending;
    }
    return { select, refresh, get loaded() { return tasks !== null; },
      counts: query => Object.fromEntries(["today", "upcoming", "overdue", "open", "completed"].map(view => [view, select(view, query).length])) };
  }
  const api = { create, matches, localDay };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else window.EnnoicTaskState = api;
})();
