// PassMark Online - Main JavaScript

document.addEventListener('DOMContentLoaded', function() {
    console.log('PassMark Online loaded');

    // Auto-dismiss alerts
    const alerts = document.querySelectorAll('.alert');
    alerts.forEach(alert => {
        setTimeout(() => {
            alert.style.opacity = '0';
            setTimeout(() => alert.remove(), 300);
        }, 5000);
    });
});

// Offline detection
window.addEventListener('online', () => {
    console.log('Back online');
    document.body.classList.remove('offline');
});

window.addEventListener('offline', () => {
    console.log('Gone offline');
    document.body.classList.add('offline');
});
