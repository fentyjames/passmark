/**
 * Student detail component for single student fee statement and report card release.
 */
function schoolFeesStudentDetail(studentId) {
  return {
    loading: true,
    studentId: studentId,
    accounts: [],
    releaseModal: false,
    selectedAccount: null,
    releaseReason: '',
    releaseError: '',
    releaseSuccess: '',
    submitting: false,

    async init() {
      await this.load();
    },

    async load() {
      try {
        const res = await Auth.apiFetch(`/api/v1/school-fees/students/${this.studentId}/`);
        if (res.ok) {
          const data = await res.json();
          this.accounts = data.accounts || [];
        }
      } catch (err) {
        console.error('Failed to load student accounts statement', err);
      } finally {
        this.loading = false;
      }
    },

    openRelease(acc) {
      this.selectedAccount = acc;
      this.releaseReason = '';
      this.releaseError = '';
      this.releaseSuccess = '';
      this.releaseModal = true;
    },

    async submitRelease() {
      if (!this.selectedAccount || !this.selectedAccount.academic_term) return;
      this.submitting = true;
      this.releaseError = '';
      this.releaseSuccess = '';

      try {
        const res = await Auth.apiFetch(`/api/v1/school-fees/students/${this.studentId}/release-report-card/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            term: this.selectedAccount.academic_term,
            reason: this.releaseReason,
          })
        });
        const data = await res.json();
        if (res.ok) {
          this.releaseSuccess = 'Report card release granted successfully.';
          const self = this;
          setTimeout(() => {
            self.releaseModal = false;
            self.releaseSuccess = '';
          }, 2000);
        } else {
          this.releaseError = data.detail || data.reason || 'Failed to grant release.';
        }
      } catch (err) {
        this.releaseError = 'Network error while granting release.';
      } finally {
        this.submitting = false;
      }
    }
  };
}
