/**
 * Billing component for term billing runs.
 */
function schoolFeesBilling() {
  return {
    loading: true,
    schedules: [],
    preview: null,

    async init() {
      try {
        const res = await Auth.apiFetch('/api/v1/school-fees/schedules/');
        if (res.ok) {
          const data = await res.json();
          this.schedules = data.results || data || [];
        }
      } catch (err) {
        console.error('Failed to load schedules for billing', err);
      } finally {
        this.loading = false;
      }
    },

    async runBilling(termId, classArmId) {
      try {
        const payload = { term: termId };
        if (classArmId) payload.class_arm = classArmId;
        const res = await Auth.apiFetch('/api/v1/school-fees/billing/run/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        return res;
      } catch (err) {
        console.error('Failed to run billing', err);
        throw err;
      }
    }
  };
}
