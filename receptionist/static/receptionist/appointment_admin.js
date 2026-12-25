
document.addEventListener("DOMContentLoaded", function () {
    const doctorField = document.getElementById("id_doctor");
    const dateField = document.getElementById("id_appointment_date");
    const timeField = document.getElementById("id_appointment_time");

    if (!doctorField || !dateField || !timeField) {
        return;
    }

    async function loadAvailableSlots() {
        const doctorId = doctorField.value;
        const appointmentDate = dateField.value;

        timeField.innerHTML = "";

        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Loading available times...";
        timeField.appendChild(placeholder);

        if (!doctorId || !appointmentDate) {
            placeholder.textContent = "Select doctor and date first";
            return;
        }

        try {
            const params = new URLSearchParams({
                doctor: doctorId,
                date: appointmentDate
            });

            const response = await fetch(
                `/api/receptionist/available-slots/?${params}`,
                { credentials: "same-origin" }
            );

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.detail || "Unable to load slots.");
            }

            timeField.innerHTML = "";

            const defaultOption = document.createElement("option");
            defaultOption.value = "";
            defaultOption.textContent = "Select an available time";
            timeField.appendChild(defaultOption);

            data.available_slots.forEach(function (slot) {
                const option = document.createElement("option");
                option.value = slot;

                const [hours, minutes] = slot.split(":");
                option.textContent = new Date(2000, 0, 1, hours, minutes)
                    .toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit"
                    });

                timeField.appendChild(option);
            });

            if (data.available_slots.length === 0) {
                defaultOption.textContent = "No available slots";
            }

        } catch (error) {
            timeField.innerHTML = "";

            const option = document.createElement("option");
            option.value = "";
            option.textContent = "Error loading available times";
            timeField.appendChild(option);

            console.error(error);
        }
    }

    doctorField.addEventListener("change", loadAvailableSlots);
    dateField.addEventListener("change", loadAvailableSlots);
});
