// Spanish for the sidebar's group titles and page labels
// (UI-STANDARDS §10).
//
// NAV in components/navConfig.tsx stays in English: it is also the
// source of URLs (/hub/<slug>), page titles and breadcrumbs, and the
// "one name per page" guard compares those in English. The sidebar
// shows each label through `navWord()`. navWords.test.ts fails when a
// NAV title or label has no Spanish here, or when an entry here no
// longer matches anything in NAV.

import { getLanguage } from "./index";

export const NAV_WORDS_ES: Record<string, string> = {
  // Group titles
  "Dashboard": "Panel",
  "MSB": "MSB",
  "Retail": "Tienda",
  "Cash a check": "Cambiar un cheque",
  "Check cashing": "Cambio de cheques",
  "Reports": "Reportes",
  "Money": "Dinero",
  "Setup": "Preparación",
  "Stores": "Tiendas",
  "Account": "Cuenta",
  "System": "Sistema",
  "Developer": "Desarrollador",
  // Page labels
  "ACH batches": "Lotes ACH",
  "Bad checks": "Cheques rebotados",
  "Check cashing report": "Reporte de cambio de cheques",
  "Checks": "Cheques",
  "Compliance": "Cumplimiento",
  "Announcements": "Anuncios",
  "Data export": "Exportar datos",
  "Audit log": "Registro de auditoría",
  "Bank accounts": "Cuentas bancarias",
  "Bank & rules": "Banco y reglas",
  "Banks": "Bancos",
  "Reconcile": "Conciliar",
  "Billing": "Facturación",
  "Companies": "Empresas",
  "Customers": "Clientes",
  "Departments": "Departamentos",
  "Devices": "Dispositivos",
  "Employees": "Empleados",
  "Invites": "Invitaciones",
  "MSB daily book": "Libro diario MSB",
  "MSB reports": "Reportes MSB",
  "Maintenance": "Mantenimiento",
  "Starting categories": "Categorías iniciales",
  "Starting lines": "Líneas iniciales",
  "Products": "Productos",
  "My activity": "Mi actividad",
  "Notifications": "Notificaciones",
  "Monthly P&L": "P&L mensual",
  "Payroll": "Nómina",
  "People": "Personas",
  "Price book": "Lista de precios",
  "Punch credentials": "Credenciales de marcación",
  "Purchases": "Compras",
  "Retail P&L": "P&L de la tienda",
  "Returned checks": "Cheques devueltos",
  "Roles & access": "Roles y acceso",

  "Schedule": "Horario",
  "Settings": "Configuración",
  "Store settings": "Configuración de la tienda",
  "Daily book": "Libro diario",
  "Chart of accounts": "Catálogo de cuentas",
  "Categories": "Categorías",
  "Fuel": "Combustible",
  "Store reports": "Reportes de la tienda",
  "Support": "Soporte",
  "TV display": "Pantalla de TV",
  "Tickets": "Solicitudes",
  "Time clock": "Reloj checador",
  "Transactions": "Transacciones",
  "Transfers": "Envíos",
  "Users": "Usuarios",
  "Team": "Equipo",
};

/** What each page is for, as its section's hub says it. */
export const NAV_DESCS_ES: Record<string, string> = {
  "MSB cash ledger and daily close-out.":
    "Libro de efectivo MSB y cierre del día.",
  "Log and review money transfers.":
    "Registre y revise envíos de dinero.",
  "Sender and recipient records.":
    "Datos de remitentes y destinatarios.",
  "Track bounced checks and recovery.":
    "Siga los cheques devueltos y su cobro.",
  "Open the check cashing app.":
    "Abra la aplicación de cambio de cheques.",
  "Money-services analytics and exports.":
    "Análisis y descargas de servicios de dinero.",
  "Every ACH batch, past and present.":
    "Todos los lotes ACH, pasados y actuales.",
  "Checks cashed, fees and bad checks.":
    "Cheques cambiados, comisiones y cheques rebotados.",
  "Money in, money out, and the day's over/short.":
    "Dinero que entra, dinero que sale y el sobrante / faltante del día.",
  "Gallons sold, delivered and in the tanks.":
    "Galones vendidos, entregados y en los tanques.",
  "Every register ticket, item by item.":
    "Cada recibo de la caja, artículo por artículo.",
  "Items, prices, and vendors.":
    "Artículos, precios y proveedores.",
  "Vendor invoices and costs.":
    "Facturas de proveedores y costos.",
  "What the store and the fuel earned, after costs.":
    "Lo que ganaron la tienda y el combustible, después de costos.",
  "Back-office reports for the storefront.":
    "Reportes de la tienda.",
  "Every store's logins.":
    "Los accesos de todas las tiendas.",
  "Every store on the platform.":
    "Todas las tiendas de la plataforma.",
  "Profile, payroll, and login for everyone here.":
    "Perfil, nómina y acceso de todos aquí.",
  "Roles, and what each one can do.":
    "Los roles y lo que cada uno puede hacer.",
  "Clock in and out of shifts.":
    "Marque la entrada y la salida de los turnos.",
  "Shift history and hours worked.":
    "Historial de turnos y horas trabajadas.",
  "Plan upcoming employee shifts.":
    "Planee los próximos turnos de los empleados.",
  "PINs employees use to punch.":
    "Los PIN con que marcan los empleados.",
  "Connect and reconcile accounts.":
    "Conecte y concilie cuentas.",
  "Categorize imported transactions.":
    "Clasifique las transacciones importadas.",
  "Your bank's own rules and yours.":
    "Las reglas de su banco y las suyas.",
  "Subscriptions, trials, deletions and discounts.":
    "Suscripciones, pruebas, eliminaciones y descuentos.",
  "Profit and loss, month by month.":
    "Ganancias y pérdidas, mes por mes.",
  "Year-end tax pack and CSV downloads.":
    "Paquete fiscal de fin de año y descargas CSV.",
  "Who changed what at your store.":
    "Quién cambió qué en su tienda.",
  "Store info, money services, billing and referrals.":
    "Datos de la tienda, servicios de dinero, facturación y referidos.",
  "Register numbers, types, tax and age limits.":
    "Números de la caja, tipos, impuesto y edad mínima.",
  "Income and expense categories for your P&L.":
    "Categorías de ingresos y gastos para su P&L.",
  "Which register figure fills which daily book line.":
    "Qué cifra de la caja llena cada línea del libro diario.",
  "In-store rate board and pairing.":
    "Tablero de tasas en la tienda y su conexión.",
  "Choose which emails you receive.":
    "Elija qué correos recibe.",
  "Your recent actions on the account.":
    "Sus acciones recientes en la cuenta.",
  "Signed-in devices and sessions.":
    "Dispositivos y sesiones abiertas.",
  "Invites to work at another store.":
    "Invitaciones para trabajar en otra tienda.",
  "Your team and what each role may do.":
    "Su equipo y lo que puede hacer cada rol.",
  "Support tickets from stores.":
    "Solicitudes de soporte de las tiendas.",
  "Who did what on the platform.":
    "Quién hizo qué en la plataforma.",
  "Banners and emails to stores.":
    "Avisos y correos a las tiendas.",
  "Maintenance mode and its message.":
    "El modo de mantenimiento y su mensaje.",
  "P&L categories a store can start with.":
    "Categorías de P&L con que puede empezar una tienda.",
  "Ready-made Daily book lines for retail stores.":
    "Líneas del libro diario ya listas para las tiendas.",
  "Names and sizes every store's scan fills in.":
    "Nombres y tamaños que se llenan al escanear en cualquier tienda.",
  "Banks a store can pick, with their rules.":
    "Bancos que una tienda puede elegir, con sus reglas.",
};

/** A NAV item's description in the current language. */
export function navDesc(english: string): string {
  if (getLanguage() === "en") return english;
  return NAV_DESCS_ES[english] ?? english;
}

/** A NAV title or label in the current language. */
export function navWord(english: string): string {
  if (getLanguage() === "en") return english;
  return NAV_WORDS_ES[english] ?? english;
}
