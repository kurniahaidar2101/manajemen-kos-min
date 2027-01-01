document.addEventListener("DOMContentLoaded", () => {
    const kamarContainer = document.getElementById("kamar-container");

    if (kamarContainer) {
        fetch('/api/kamar')
            .then(response => response.json())
            .then(data => {
                if (data.length === 0) {
                    kamarContainer.innerHTML = `
                        <div class="col-span-full text-center py-10 bg-white rounded-2xl border border-dashed border-slate-300">
                            <i class="fas fa-box-open text-4xl text-slate-300 mb-3"></i>
                            <p class="text-slate-500 font-medium">Belum ada data kamar terdaftar.</p>
                        </div>`;
                    return;
                }

                kamarContainer.innerHTML = "";
                data.forEach(kamar => {
                    const isKosong = kamar.status === 'Kosong';
                    const statusBg = isKosong ? 'bg-emerald-50 text-emerald-600 border-emerald-200' : 'bg-rose-50 text-rose-600 border-rose-200';
                    const statusIcon = isKosong ? '<i class="fas fa-check-circle"></i>' : '<i class="fas fa-lock"></i>';
                    const hoverBorder = isKosong ? 'hover:border-emerald-300' : 'hover:border-rose-300';
                    const topBg = isKosong ? 'from-emerald-50 to-transparent' : 'from-rose-50 to-transparent';

                    const card = `
                        <div class="bg-white border border-slate-100 rounded-2xl p-5 shadow-[0_4px_20px_-5px_rgba(0,0,0,0.05)] ${hoverBorder} hover:-translate-y-1 transition-all duration-300 relative overflow-hidden group">
                            <div class="absolute top-0 right-0 w-24 h-24 bg-gradient-to-bl ${topBg} rounded-bl-full -z-10 opacity-50 group-hover:scale-110 transition-transform"></div>
                            <div class="flex justify-between items-start mb-6">
                                <div>
                                    <p class="text-slate-400 text-xs font-semibold uppercase tracking-widest mb-1">Nomor Kamar</p>
                                    <h3 class="text-3xl font-black text-slate-800">${kamar.nomor_kamar}</h3>
                                </div>
                                <span class="text-xs px-3 py-1.5 rounded-full font-bold border flex items-center gap-1.5 shadow-sm ${statusBg}">
                                    ${statusIcon} ${kamar.status}
                                </span>
                            </div>
                            <div class="pt-4 border-t border-slate-100 flex justify-between items-center">
                                <div class="text-indigo-600 font-bold text-lg">
                                    <i class="fas fa-wallet mr-1.5 text-indigo-300"></i> Rp ${kamar.harga.toLocaleString('id-ID')}
                                    <span class="text-xs font-medium text-slate-400">/bln</span>
                                </div>
                            </div>
                        </div>
                    `;
                    kamarContainer.innerHTML += card;
                });
            })
            .catch(error => console.error("Error fetching data:", error));
    }
});