/**
 * CRM Module: init.js
 * Extracted during architectural refactoring
 */

        document.addEventListener('DOMContentLoaded', () => {
            flatpickr("#m_date", { locale: "ru", dateFormat: "Y-m-d", minDate: "today" });
            flatpickr("#eb_date", { locale: "ru", dateFormat: "Y-m-d" });
            
            checkAuthAndInit();
        });

        async function initDashboard() {
            initRoiDate();
            // Load dashboard data in parallel so slow endpoints don't block other tabs
            fetchBookings();
            fetchReactivationStats();
            fetchReactivationClients();
            fetchFullClients();
            // Start default reactivator auto-polling if reactivator is active
            if (document.getElementById('nav-reactivator')?.classList.contains('active')) {
                startReactivatorTabPolling();
            }
            if (document.getElementById('nav-analytics')?.classList.contains('active')) {
                loadRoiAnalytics();
            }
        }

