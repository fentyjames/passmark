/**
 * Structure component for School Fee items and schedules.
 */
function schoolFeesStructure() {
  return {
    loading: true,
    schedules: [],
    items: [],

    async init() {
      try {
        const [schedRes, itemsRes] = await Promise.all([
          Auth.apiFetch('/api/v1/school-fees/schedules/'),
          Auth.apiFetch('/api/v1/school-fees/fee-items/')
        ]);
        if (schedRes.ok) {
          const data = await schedRes.json();
          this.schedules = data.results || data || [];
        }
        if (itemsRes.ok) {
          const data = await itemsRes.json();
          this.items = data.results || data || [];
        }
      } catch (err) {
        console.error('Failed to load fee structure', err);
      } finally {
        this.loading = false;
      }
    }
  };
}
