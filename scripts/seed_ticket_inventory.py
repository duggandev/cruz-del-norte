"""Crea inventario comprable para hoy y los días siguientes en Neon.

La operación es idempotente: cada fecha y salida recibe un identificador
determinista, y solo se crean los asientos que todavía no existen.
"""

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.shared.config import settings
from app.shared.database import SessionLocal
from app.shared.models import AsientoViaje, Viaje


LIMA = ZoneInfo("America/Lima")
TRIP_ID_BASE = 20_000_000
SCHEDULES = (
    ("Lima", "Ica", "07:30", 6500, "DOS_PISOS_48"),
    ("Lima", "Ica", "14:00", 7000, "UN_PISO_48"),
    ("Ica", "Lima", "10:30", 6500, "DOS_PISOS_48"),
    ("Ica", "Lima", "18:30", 7000, "UN_PISO_48"),
    ("Lima", "Chimbote", "08:30", 8500, "DOS_PISOS_48"),
    ("Lima", "Chimbote", "20:00", 9000, "DOS_PISOS_48"),
    ("Chimbote", "Lima", "09:30", 8500, "DOS_PISOS_48"),
    ("Chimbote", "Lima", "21:30", 9000, "DOS_PISOS_48"),
    ("Lima", "Trujillo", "22:00", 11000, "DOS_PISOS_48"),
    ("Trujillo", "Lima", "22:30", 11000, "DOS_PISOS_48"),
)


def trip_id(target_date: date, schedule_index: int) -> int:
    return TRIP_ID_BASE + target_date.toordinal() * 100 + schedule_index


def seed_inventory(start_date: date, days: int) -> tuple[int, int]:
    targets = [start_date + timedelta(days=offset) for offset in range(days)]
    definitions = [
        (trip_id(target, index), target, schedule)
        for target in targets
        for index, schedule in enumerate(SCHEDULES, start=1)
    ]
    ids = [item[0] for item in definitions]

    created_trips = 0
    created_seats = 0
    with SessionLocal.begin() as db:
        existing_trips = {
            item.id_viaje: item
            for item in db.scalars(select(Viaje).where(Viaje.id_viaje.in_(ids)))
        }
        existing_seats = set(
            db.execute(
                select(AsientoViaje.id_viaje, AsientoViaje.id_asiento).where(
                    AsientoViaje.id_viaje.in_(ids)
                )
            ).all()
        )

        for item_id, target, schedule in definitions:
            origin, destination, departure, fare, bus_type = schedule
            capacity = 60 if bus_type == "DOS_PISOS_48" else 48
            trip = existing_trips.get(item_id)
            if trip is None:
                trip = Viaje(
                    id_viaje=item_id,
                    origen=origin,
                    destino=destination,
                    fecha=target,
                    hora_salida=departure,
                    tarifa_centavos=fare,
                    estado="PROGRAMADO",
                    tipo_bus=bus_type,
                    pisos=2 if capacity == 60 else 1,
                    capacidad=capacity,
                )
                db.add(trip)
                created_trips += 1
            elif (trip.fecha, trip.origen, trip.destino, trip.hora_salida) != (
                target,
                origin,
                destination,
                departure,
            ):
                raise RuntimeError(f"El id de inventario {item_id} ya pertenece a otro viaje.")
            else:
                trip.estado = "PROGRAMADO"

        # Persist parent rows before the bulk insert of seats so PostgreSQL can
        # validate the foreign key in the same transaction.
        db.flush()

        for item_id, _target, schedule in definitions:
            _origin, _destination, _departure, _fare, bus_type = schedule
            capacity = 60 if bus_type == "DOS_PISOS_48" else 48
            for seat_number in range(1, capacity + 1):
                if (item_id, seat_number) not in existing_seats:
                    db.add(
                        AsientoViaje(
                            id_viaje=item_id,
                            id_asiento=seat_number,
                            estado="DISPONIBLE",
                        )
                    )
                    created_seats += 1

    return created_trips, created_seats


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=datetime.now(LIMA).date(),
        help="Primera fecha a cargar en formato YYYY-MM-DD (por defecto, hoy en Lima).",
    )
    parser.add_argument("--days", type=int, default=2, help="Cantidad de días consecutivos.")
    args = parser.parse_args()

    if args.days < 1:
        raise SystemExit("--days debe ser mayor o igual que 1.")
    if settings.app_env.lower() not in {"academic_demo", "development", "dev"}:
        raise SystemExit("Este sembrado solo está habilitado en entornos académicos o de desarrollo.")

    trips, seats = seed_inventory(args.start_date, args.days)
    last_date = args.start_date + timedelta(days=args.days - 1)
    print(
        f"Inventario {args.start_date.isoformat()}..{last_date.isoformat()}: "
        f"{trips} viajes y {seats} asientos creados."
    )


if __name__ == "__main__":
    main()
