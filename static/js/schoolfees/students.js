/**
 * Students component for listing student fee accounts.
 */
function schoolFeesStudents() {
  return {
    loading: true,
    accounts: [],

    async init() {
      try {
        const res = await Auth.apiFetch('/api/v1/school-fees/accounts/');
        if (res.ok) {
          const data = await res.json();
          this.accounts = data.results || data || [];
        }
      } catch (err) {
        console.error('Failed to load student accounts', err);
      } finally {
        this.loading = false;
      }
    }
  };
}
