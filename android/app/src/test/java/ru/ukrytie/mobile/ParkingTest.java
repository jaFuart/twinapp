package ru.ukrytie.mobile;

import org.junit.Test;

import java.util.Arrays;
import java.util.UUID;

import static org.junit.Assert.*;

public final class ParkingTest {
    private static String uuid() { return UUID.randomUUID().toString(); }

    @Test public void choicesMatchTheBrowser() {
        assertEquals(3, Parking.Reason.values().length);
        String[][] options = {
                {"blocked","Вы перекрыли выезд","Выйду через 3 минуты","Уже иду"},
                {"lights","У вас горят фары","Спасибо, сейчас выключу","Они погаснут сами"},
                {"window","Открыто окно","Спасибо, проверю","Я рядом, уже иду"}
        };
        for (String[] row : options) {
            Parking.Reason reason = Parking.Reason.parse(row[0]);
            assertEquals(row[1],reason.title);
            assertEquals(row[2],reason.answer(0));
            assertEquals(row[3],reason.answer(1));
            assertNotEquals(reason.action(0),reason.action(1));
        }
    }

    @Test public void noUntrustedTextOrThirdAnswer() {
        assertThrows(IllegalArgumentException.class, () -> Parking.Reason.parse("Для связи позвоните"));
        assertThrows(IllegalArgumentException.class, () -> Parking.Reason.parse(null));
        assertThrows(IllegalArgumentException.class, () -> Parking.Reason.LIGHTS.action(-1));
        assertThrows(IllegalArgumentException.class, () -> Parking.Reason.WINDOW.answer(2));
    }

    @Test public void actionsBoundToOneGrantAndOneSignal() {
        String grant = uuid(), signal = uuid();
        assertTrue(Parking.validAction(grant,grant,signal,"0"));
        assertTrue(Parking.validAction(grant,grant,signal,"1"));
        assertFalse(Parking.validAction(grant,uuid(),signal,"1"));
        assertFalse(Parking.validAction(null,null,signal,"1"));
        for (String fake : new String[]{null, "", "../", "a?", "0", "é", "123", signal + "/events"}) {
            assertFalse(Parking.validAction(grant,grant,fake,"0"));
        }
        for (String invalid : new String[]{null,"","2","-1","00","1 ","1/other"}) {
            assertFalse(Parking.validAction(grant,grant,signal,invalid));
        }
    }

    @Test public void rejectsExpiredOrInvalidSignals() {
        for (int ttl : new int[]{-1,0,1201,Integer.MAX_VALUE}) {
            assertThrows(IllegalArgumentException.class, () -> new Parking.Signal(uuid(),"lights",-1,42,ttl));
        }
        assertThrows(IllegalArgumentException.class, () -> new Parking.Signal("bad","window",0,42,1));
        assertThrows(IllegalArgumentException.class, () -> new Parking.Signal(uuid(),"lights",2,42,1));
        assertThrows(IllegalArgumentException.class, () -> new Parking.Signal(uuid(),"bad",0,42,1));
        assertThrows(IllegalArgumentException.class, () -> new Parking.Signal(uuid(),"window",0,0,1));
        assertEquals(-1, new Parking.Signal(uuid(),"blocked",-1,42,1200).answer);
        assertEquals(1, new Parking.Signal(uuid(),"blocked",1,42,1).remaining);
    }

    private static String[] matrix() {
        String[] result = new String[29];
        Arrays.fill(result,"00000000000000000000000000000");
        result[4] = "00001111111000000011111110000";
        result[24] = "00001111111000000000000000000";
        return result;
    }

    @Test public void qrNeedsSquareDimensionsAndQuietZone() {
        assertTrue(Parking.validMatrix(matrix()));
        assertFalse(Parking.validMatrix(null));
        assertFalse(Parking.validMatrix(new String[0]));
        assertFalse(Parking.validMatrix(new String[190]));
        for (int spot : new int[]{0,3,4,19,24,28}) {
            String[] sample = matrix();
            sample[spot] = "1" + sample[spot].substring(1);
            assertFalse(Parking.validMatrix(sample));
        }
        String[] sample = matrix();
        sample[2] = sample[4];
        assertFalse(Parking.validMatrix(sample));
        sample = matrix();
        sample[4] = sample[0];
        assertFalse(Parking.validMatrix(sample));
        sample = matrix();
        sample[8] = sample[8].substring(1);
        assertFalse(Parking.validMatrix(sample));
        sample = matrix();
        sample[8] = "00000x" + sample[8].substring(6);
        assertFalse(Parking.validMatrix(sample));
    }
}
