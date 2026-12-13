import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public final class Retail {
    private static final int MAX_QUANTITY = 10_000;
    private static final int MAX_CODES = 100;

    record Item(String code, int quantity) {}
    record Allocation(String lotId, int quantity, int price) {}
    record Sale(String id, List<Allocation> lines, long total) {}

    abstract static class StockLot {
        final String id;
        int remaining;

        StockLot(String id, int remaining) {
            this.id = id;
            this.remaining = remaining;
        }

        abstract boolean eligibleOn(LocalDate day);
    }

    static final class DatedLot extends StockLot {
        final LocalDate receivedOn;
        final LocalDate validThrough;

        DatedLot(String id, int remaining, String received, String through) {
            super(id, remaining);
            receivedOn = LocalDate.parse(received);
            validThrough = LocalDate.parse(through);
        }

        @Override
        boolean eligibleOn(LocalDate day) {
            return remaining > 0 && !receivedOn.isAfter(day)
                && !validThrough.isBefore(day);
        }
    }

    interface Repository {
        boolean hasStore(String store);
        boolean hasSale(String id);
        int price(String store, String code);
        List<DatedLot> eligibleLots(String store, String code, LocalDate day);
        void save(Sale sale);
    }

    static final class MemoryRepository implements Repository {
        private record Key(String store, String code) {}
        private final Map<Key, Integer> prices = new HashMap<>();
        private final Map<Key, List<DatedLot>> lots = new HashMap<>();
        private final Map<String, DatedLot> lotsById = new HashMap<>();
        private final Map<String, Sale> sales = new HashMap<>();

        MemoryRepository() {
            prices.put(new Key("N1", "MILK"), 8990);
            prices.put(new Key("N1", "BREAD"), 5500);
            prices.put(new Key("N2", "MILK"), 9190);
            add("N1", "MILK", "M00", 10, "2026-11-15", "2026-11-24");
            add("N1", "MILK", "M01", 3, "2026-11-23", "2026-11-25");
            add("N1", "MILK", "M02", 5, "2026-11-23", "2026-11-27");
            add("N1", "MILK", "M03", 4, "2026-11-24", "2026-11-27");
            add("N1", "MILK", "M04", 7, "2026-11-26", "2026-11-30");
            add("N1", "MILK", "M05", 0, "2026-11-24", "2026-11-26");
            add("N2", "MILK", "M90", 20, "2026-11-23", "2026-11-30");
            add("N1", "BREAD", "B01", 6, "2026-11-24", "2026-11-26");
        }

        private void add(String store, String code, String id, int remaining,
                         String received, String through) {
            var lot = new DatedLot(id, remaining, received, through);
            lots.computeIfAbsent(new Key(store, code), key -> new ArrayList<>())
                .add(lot);
            lotsById.put(id, lot);
        }

        @Override
        public boolean hasStore(String store) {
            return "N1".equals(store) || "N2".equals(store);
        }

        @Override
        public boolean hasSale(String id) {
            return sales.containsKey(id);
        }

        @Override
        public int price(String store, String code) {
            Integer price = prices.get(new Key(store, code));
            if (price == null) {
                throw new IllegalArgumentException("UNKNOWN_PRODUCT");
            }
            return price;
        }

        @Override
        public List<DatedLot> eligibleLots(String store, String code, LocalDate day) {
            return lots.getOrDefault(new Key(store, code), List.of()).stream()
                .filter(lot -> lot.eligibleOn(day))
                .sorted(Comparator.comparing((DatedLot lot) -> lot.validThrough)
                    .thenComparing(lot -> lot.id))
                .toList();
        }

        @Override
        public void save(Sale sale) {
            for (var line : sale.lines()) {
                lotsById.get(line.lotId()).remaining -= line.quantity();
            }
            sales.put(sale.id(), sale);
        }
    }

    static final class CheckoutService {
        private final Repository repository;

        CheckoutService(Repository repository) {
            this.repository = repository;
        }

        private Map<String, Integer> basketTotals(List<Item> items) {
            Map<String, Integer> totals = new LinkedHashMap<>();
            for (var item : items) {
                if (item.code().isEmpty() || item.quantity() <= 0
                    || item.quantity() > MAX_QUANTITY) {
                    throw new IllegalArgumentException("INVALID_BASKET");
                }
                int sum = totals.merge(item.code(), item.quantity(), Integer::sum);
                if (sum > MAX_QUANTITY || totals.size() > MAX_CODES) {
                    throw new IllegalArgumentException("INVALID_BASKET");
                }
            }
            if (totals.isEmpty()) {
                throw new IllegalArgumentException("INVALID_BASKET");
            }
            return totals;
        }

        Sale register(String id, String store, LocalDate day, List<Item> items) {
            if (id.isEmpty() || store.isEmpty() || day == null) {
                throw new IllegalArgumentException("INVALID_SALE");
            }
            var totals = basketTotals(items);
            if (repository.hasSale(id)) {
                throw new IllegalArgumentException("DUPLICATE_SALE");
            }
            if (!repository.hasStore(store)) {
                throw new IllegalArgumentException("UNKNOWN_STORE");
            }
            List<Allocation> plan = new ArrayList<>();
            long total = 0;
            for (var entry : totals.entrySet()) {
                String code = entry.getKey();
                int need = entry.getValue();
                int price = repository.price(store, code);
                for (var lot : repository.eligibleLots(store, code, day)) {
                    int quantity = Math.min(need, lot.remaining);
                    plan.add(new Allocation(lot.id, quantity, price));
                    total += (long) quantity * price;
                    need -= quantity;
                    if (need == 0) {
                        break;
                    }
                }
                if (need > 0) {
                    throw new IllegalArgumentException("INSUFFICIENT_STOCK");
                }
            }
            var sale = new Sale(id, List.copyOf(plan), total);
            repository.save(sale);
            return sale;
        }
    }

    private static List<Item> items(String basket) {
        List<Item> result = new ArrayList<>();
        if (!basket.equals("-")) {
            for (String token : basket.split(",")) {
                String[] pair = token.split(":", -1);
                result.add(new Item(pair[0], Integer.parseInt(pair[1])));
            }
        }
        return result;
    }

    private static String checkCase(CheckoutService checkout, String[] row) {
        try {
            Sale sale = checkout.register(
                row[0], row[1], LocalDate.parse(row[2]), items(row[3]));
            String plan = String.join(",", sale.lines().stream()
                .map(line -> line.lotId() + ":" + line.quantity()).toList());
            return plan + "\t" + sale.total();
        } catch (IllegalArgumentException error) {
            return error.getMessage() + "\t-";
        }
    }

    private static void require(boolean condition, String id) {
        if (!condition) {
            throw new AssertionError(id);
        }
        System.out.println(id + " OK");
    }

    private static void runCases(Path path) throws IOException {
        for (String line : Files.readAllLines(path).stream().skip(1).toList()) {
            String[] row = line.split("\t");
            String actual = checkCase(new CheckoutService(new MemoryRepository()), row);
            require(actual.equals(row[4] + "\t" + row[5]), row[0]);
        }

        var service = new CheckoutService(new MemoryRepository());
        String day = "2026-11-25";
        require(checkCase(service, new String[]{"R", "N1", day, "MILK:1,BREAD:7"})
                .equals("INSUFFICIENT_STOCK\t-")
            && checkCase(service, new String[]{"R", "N1", day, "MILK:3"})
                .equals("M01:3\t26970"), "J16");
        require(checkCase(service, new String[]{"R", "N1", day, "MILK:1"})
                .equals("DUPLICATE_SALE\t-")
            && checkCase(service, new String[]{"R2", "N1", day, "MILK:5"})
                .equals("M02:5\t44950"), "J17");
    }

    public static void main(String[] args) throws IOException {
        if (args.length == 0) {
            runCases(Path.of("tests", "cases.tsv"));
        } else if (args.length == 1) {
            runCases(Path.of(args[0]));
        } else if (args.length == 5 && args[0].equals("sell")) {
            String[] row = {args[1], args[2], args[3], args[4]};
            System.out.println(checkCase(new CheckoutService(new MemoryRepository()), row));
        } else {
            throw new IllegalArgumentException("Use: sell ID STORE DATE CODE:QTY,...");
        }
    }
}