/* static/js/schoolfees/settings.js */
function schoolFeesSettings() {
  return {
    loading: true,
    settings: {},
    staff: [],
    async init() {
      try {
        const [setRes, stRes] = await Promise.all([
          Auth.apiFetch('/api/v1/school-fees/settings/'),
          Auth.apiFetch('/api/v1/school-fees/staff/')
        ]);
        if (setRes.ok) this.settings = await setRes.json();
        if (stRes.ok) {
          const data = await stRes.json();
          this.staff = data.results || data || [];
        }
      } catch (err) {
        console.error('Failed to load settings', err);
      } finally {
        this.loading = false;
      }
    }
  };
}
