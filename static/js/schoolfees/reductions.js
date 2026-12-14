/* static/js/schoolfees/reductions.js */
function schoolFeesReductions() {
  return {
    loading: true,
    discounts: [],
    scholarships: [],
    awards: [],
    async init() {
      try {
        const [discRes, schRes, awRes] = await Promise.all([
          Auth.apiFetch('/api/v1/school-fees/discounts/'),
          Auth.apiFetch('/api/v1/school-fees/scholarships/'),
          Auth.apiFetch('/api/v1/school-fees/awards/')
        ]);
        if (discRes.ok) {
          const data = await discRes.json();
          this.discounts = data.results || data || [];
        }
        if (schRes.ok) {
          const data = await schRes.json();
          this.scholarships = data.results || data || [];
        }
        if (awRes.ok) {
          const data = await awRes.json();
          this.awards = data.results || data || [];
        }
      } catch (err) {
        console.error('Failed to load reductions data', err);
      } finally {
        this.loading = false;
      }
    }
  };
}
