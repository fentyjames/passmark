/**
 * Payments component for school fee payments and verification.
 */
function schoolFeesPayments() {
  return {
    loading: true,
    payments: [],

    async init() {
      try {
        const res = await Auth.apiFetch('/api/v1/school-fees/payments/');
        if (res.ok) {
          const data = await res.json();
          this.payments = data.results || data || [];
        }
      } catch (err) {
        console.error('Failed to load payments', err);
      } finally {
        this.loading = false;
      }
    },

    async recordPayment(paymentData) {
      const isFile = paymentData.evidence instanceof File;
      const opts = {
        method: 'POST',
        body: isFile ? paymentData.formData : JSON.stringify(paymentData)
      };
      if (!isFile) {
        opts.headers = { 'Content-Type': 'application/json' };
        return Auth.apiFetchQueued('/api/v1/school-fees/payments/', opts);
      }
      return Auth.apiFetch('/api/v1/school-fees/payments/', opts);
    }
  };
}
