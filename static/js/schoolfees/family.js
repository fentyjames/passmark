/**
 * Family and Student Self-Service for School Fees.
 * Used on the Parent Dashboard and the /my/finance/ page.
 */
(function () {
  'use strict';

  window.parentFeesCard = function (studentId) {
    return {
      studentId: studentId,
      loading: true,
      accounts: [],
      hasAccounts: false,
      totalOutstanding: '0.00',
      currency: 'SLE',
      reportModalOpen: false,
      reportAccount: null,
      reportForm: {
        amount: '',
        method: 'cash',
        provider: '',
        transaction_reference: '',
        received_at: '',
        evidence: null,
      },
      submitting: false,
      errorMsg: '',
      successMsg: '',

      async init() {
        if (!this.studentId) {
          this.loading = false;
          return;
        }
        await this.load();
      },

      async load() {
        this.loading = true;
        try {
          var res = await Auth.apiFetch('/api/v1/school-fees/children/' + this.studentId + '/', {
            headers: { 'Accept': 'application/json' }
          });
          if (res && res.ok) {
            var data = await res.json();
            this.accounts = data.accounts || [];
            this.hasAccounts = this.accounts.length > 0;
            if (this.hasAccounts) {
              this.currency = this.accounts[0].currency || 'SLE';
              var total = 0;
              for (var i = 0; i < this.accounts.length; i++) {
                var bal = parseFloat(this.accounts[i].totals ? this.accounts[i].totals.outstanding : 0);
                if (!isNaN(bal)) total += bal;
              }
              this.totalOutstanding = total.toFixed(2);
            }
          }
        } catch (err) {
          console.error('Failed to load child school fees', err);
        } finally {
          this.loading = false;
        }
      },

      openReport(acc) {
        this.reportAccount = acc;
        this.reportForm = {
          amount: acc && acc.totals ? (acc.totals.outstanding || '') : '',
          method: 'mobile_money',
          provider: 'orange_money',
          transaction_reference: '',
          received_at: new Date().toISOString().slice(0, 16),
          evidence: null,
        };
        this.errorMsg = '';
        this.successMsg = '';
        this.reportModalOpen = true;
      },

      handleFileChange(event) {
        var files = event.target.files;
        if (files && files.length > 0) {
          this.reportForm.evidence = files[0];
        }
      },

      async submitReport() {
        if (!this.reportAccount) return;
        this.submitting = true;
        this.errorMsg = '';
        this.successMsg = '';

        var fd = new FormData();
        fd.append('account', this.reportAccount.id);
        fd.append('amount', this.reportForm.amount);
        fd.append('method', this.reportForm.method);
        if (this.reportForm.provider) fd.append('provider', this.reportForm.provider);
        if (this.reportForm.transaction_reference) fd.append('transaction_reference', this.reportForm.transaction_reference);
        if (this.reportForm.received_at) fd.append('received_at', this.reportForm.received_at);
        if (this.reportForm.evidence) fd.append('evidence', this.reportForm.evidence);

        try {
          var res = await Auth.apiFetch('/api/v1/school-fees/children/' + this.studentId + '/payments/', {
            method: 'POST',
            body: fd,
          });
          var data = res ? await res.json() : {};
          if (res && res.ok) {
            this.successMsg = 'Payment report submitted successfully. It will be verified by the school bursar.';
            await this.load();
            var self = this;
            setTimeout(function () {
              self.reportModalOpen = false;
              self.successMsg = '';
            }, 2500);
          } else {
            this.errorMsg = data.detail || (data.amount ? data.amount : 'Failed to submit payment report.');
          }
        } catch (err) {
          this.errorMsg = 'Network error while submitting payment.';
        } finally {
          this.submitting = false;
        }
      },

      statementUrl() {
        return '/api/v1/school-fees/children/' + this.studentId + '/statement/?fmt=pdf';
      },

      receiptUrl(paymentId) {
        return '/api/v1/school-fees/children/' + this.studentId + '/receipts/' + paymentId + '/';
      }
    };
  };

  window.studentSchoolFees = function () {
    return {
      loading: true,
      accounts: [],
      hasAccounts: false,
      totalOutstanding: '0.00',
      currency: 'SLE',
      reportModalOpen: false,
      reportAccount: null,
      reportForm: {
        amount: '',
        method: 'cash',
        provider: '',
        transaction_reference: '',
        received_at: '',
        evidence: null,
      },
      submitting: false,
      errorMsg: '',
      successMsg: '',

      async init() {
        await this.load();
      },

      async load() {
        this.loading = true;
        try {
          var res = await Auth.apiFetch('/api/v1/school-fees/my/', {
            headers: { 'Accept': 'application/json' }
          });
          if (res && res.ok) {
            var data = await res.json();
            this.accounts = data.accounts || [];
            this.hasAccounts = this.accounts.length > 0;
            if (this.hasAccounts) {
              this.currency = this.accounts[0].currency || 'SLE';
              var total = 0;
              for (var i = 0; i < this.accounts.length; i++) {
                var bal = parseFloat(this.accounts[i].totals ? this.accounts[i].totals.outstanding : 0);
                if (!isNaN(bal)) total += bal;
              }
              this.totalOutstanding = total.toFixed(2);
            }
          }
        } catch (err) {
          console.error('Failed to load student school fees', err);
        } finally {
          this.loading = false;
        }
      },

      openReport(acc) {
        this.reportAccount = acc;
        this.reportForm = {
          amount: acc && acc.totals ? (acc.totals.outstanding || '') : '',
          method: 'mobile_money',
          provider: 'orange_money',
          transaction_reference: '',
          received_at: new Date().toISOString().slice(0, 16),
          evidence: null,
        };
        this.errorMsg = '';
        this.successMsg = '';
        this.reportModalOpen = true;
      },

      handleFileChange(event) {
        var files = event.target.files;
        if (files && files.length > 0) {
          this.reportForm.evidence = files[0];
        }
      },

      async submitReport() {
        if (!this.reportAccount) return;
        this.submitting = true;
        this.errorMsg = '';
        this.successMsg = '';

        var fd = new FormData();
        fd.append('account', this.reportAccount.id);
        fd.append('amount', this.reportForm.amount);
        fd.append('method', this.reportForm.method);
        if (this.reportForm.provider) fd.append('provider', this.reportForm.provider);
        if (this.reportForm.transaction_reference) fd.append('transaction_reference', this.reportForm.transaction_reference);
        if (this.reportForm.received_at) fd.append('received_at', this.reportForm.received_at);
        if (this.reportForm.evidence) fd.append('evidence', this.reportForm.evidence);

        try {
          var res = await Auth.apiFetch('/api/v1/school-fees/my/payments/', {
            method: 'POST',
            body: fd,
          });
          var data = res ? await res.json() : {};
          if (res && res.ok) {
            this.successMsg = 'Payment report submitted successfully. It will be verified by the school bursar.';
            await this.load();
            var self = this;
            setTimeout(function () {
              self.reportModalOpen = false;
              self.successMsg = '';
            }, 2500);
          } else {
            this.errorMsg = data.detail || (data.amount ? data.amount : 'Failed to submit payment report.');
          }
        } catch (err) {
          this.errorMsg = 'Network error while submitting payment.';
        } finally {
          this.submitting = false;
        }
      },

      statementUrl() {
        return '/api/v1/school-fees/my/statement/?fmt=pdf';
      },

      receiptUrl(paymentId) {
        return '/api/v1/school-fees/my/receipts/' + paymentId + '/';
      }
    };
  };

  window.myCombinedFinance = function () {
    var mf = typeof window.myFinance === 'function' ? window.myFinance() : {};
    var sf = typeof window.studentSchoolFees === 'function' ? window.studentSchoolFees() : {};
    return Object.assign({}, mf, {
      schoolFees: sf,
      activeFinanceTab: 'course',
      receiptModalOpen: false,
      selectedReceipt: null,
      receiptSearch: '',
      allReceipts() {
        var list = (this.profile && this.profile.receipts) ? this.profile.receipts.slice() : [];
        if (this.receiptSearch) {
          var q = this.receiptSearch.toLowerCase();
          list = list.filter(function (r) {
            return (r.receipt_number && r.receipt_number.toLowerCase().indexOf(q) !== -1) ||
                   (r.title && r.title.toLowerCase().indexOf(q) !== -1) ||
                   (r.transaction_reference && r.transaction_reference.toLowerCase().indexOf(q) !== -1) ||
                   (r.method && r.method.toLowerCase().indexOf(q) !== -1) ||
                   (r.provider && r.provider.toLowerCase().indexOf(q) !== -1);
          });
        }
        return list;
      },
      openReceiptModal(r) {
        this.selectedReceipt = r;
        this.receiptModalOpen = true;
        this.$nextTick(function () {
          var d = document.getElementById('mf-receipt-dialog');
          if (d && typeof d.showModal === 'function') d.showModal();
        });
      },
      closeReceiptModal() {
        this.receiptModalOpen = false;
        var d = document.getElementById('mf-receipt-dialog');
        if (d && typeof d.close === 'function') d.close();
      },
      async init() {
        if (typeof mf.init === 'function') await mf.init.call(this);
        if (typeof sf.init === 'function') await sf.init.call(this.schoolFees);
      }
    });
  };
})();
