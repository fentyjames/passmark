/**
 * Overview component for School Fee Management.
 */
function schoolFeesOverview() {
  return {
    loading: true,
    overview: {},

    async init() {
      try {
        const res = await Auth.apiFetch('/api/v1/school-fees/me/');
        if (res.ok) {
          const data = await res.json();
          this.overview = data || {};
        }
      } catch (err) {
        console.error('Failed to load school fees overview', err);
      } finally {
        this.loading = false;
      }
    }
  };
}
